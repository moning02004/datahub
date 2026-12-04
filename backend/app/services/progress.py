"""작업 진행 단계 (앱 등록·DB/버킷/계정/키 추가).

화면은 요청에 `X-Console-Op: <임의 ID>` 를 붙여 보내고, 응답을 기다리는 동안 `GET /ops/<ID>` 로 단계를 폴링한다.
걸린 시간은 감사 로그 detail.steps 에도 남겨 나중에 어느 단계가 느렸는지 볼 수 있다.

- 라우터: `op = progress.begin(request)` 후 `async with op.step("…")`
- 서비스 함수(pg_admin 등): `async with progress.step("…")` — 지금 요청의 작업(contextvar)에 붙는다. 작업이 없으면 아무것도 안 함
- 단계 이름에는 리소스 이름만 넣는다. **비밀번호·시크릿은 절대 넣지 않는다** (로그인한 관리자만 보지만 감사 로그에 남는다)
- 메모리에만 둔다 (api 재시작 시 사라짐). 오래된 작업은 TTL·개수 제한으로 지운다
"""

import re
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from fastapi import Request

TTL = 600.0
MAX_OPS = 200
OP_HEADER = "x-console-op"
_OP_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


@dataclass
class Step:
    label: str
    depth: int = 0  # 다른 단계 안에서 시작한 세부 단계면 1 이상 (화면에서 들여쓰기)
    status: str = "running"  # running | ok | failed
    started: float = field(default_factory=time.monotonic)
    ms: int | None = None

    def elapsed_ms(self) -> int:
        return self.ms if self.ms is not None else int((time.monotonic() - self.started) * 1000)


@dataclass
class Op:
    id: str | None
    started: float = field(default_factory=time.monotonic)
    steps: list[Step] = field(default_factory=list)
    _depth: int = 0  # 한 요청 안의 단계는 순서대로 돈다 (병렬 없음) → 단순 카운터로 충분

    @asynccontextmanager
    async def step(self, label: str):
        s = Step(label, depth=self._depth)
        self.steps.append(s)
        self._depth += 1
        try:
            yield s
        except BaseException:
            s.status = "failed"
            raise
        else:
            s.status = "ok"
        finally:
            self._depth -= 1
            s.ms = int((time.monotonic() - s.started) * 1000)

    def view(self) -> dict:
        return {"steps": [{"label": s.label, "status": s.status, "ms": s.elapsed_ms(), "depth": s.depth}
                          for s in self.steps],
                "elapsed_ms": int((time.monotonic() - self.started) * 1000)}

    def summary(self) -> list[dict]:
        """감사 로그용: [{"step": 이름, "ms": 걸린 시간, "ok": 성공 여부}]"""
        return [{"step": s.label, "ms": s.elapsed_ms(), "ok": s.status == "ok", **({"depth": s.depth} if s.depth else {})}
                for s in self.steps]


_ops: "OrderedDict[str, Op]" = OrderedDict()
_current: ContextVar[Op | None] = ContextVar("progress_op", default=None)


def _prune() -> None:
    now = time.monotonic()
    while _ops and (len(_ops) > MAX_OPS or now - next(iter(_ops.values())).started > TTL):
        _ops.popitem(last=False)


def begin(request: Request | None = None) -> Op:
    """이 요청의 작업을 시작한다. 헤더의 ID 가 올바르면 폴링할 수 있게 등록."""
    raw = request.headers.get(OP_HEADER) if request is not None else None
    op = Op(id=raw if raw and _OP_ID.match(raw) else None)
    _prune()
    if op.id:
        _ops.pop(op.id, None)
        _ops[op.id] = op
    _current.set(op)
    return op


def get(op_id: str) -> Op | None:
    _prune()
    return _ops.get(op_id)


@asynccontextmanager
async def step(label: str):
    """지금 요청의 작업에 단계를 붙인다 (작업이 없으면 그냥 실행)."""
    op = _current.get()
    if op is None:
        yield None
        return
    async with op.step(label) as s:
        yield s
