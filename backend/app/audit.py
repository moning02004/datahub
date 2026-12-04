"""감사 로그.

- add(): 세션에 기록만 추가 (commit 은 호출한 쪽). 상태 변경과 **같은 트랜잭션**에서 commit 할 때 쓴다 →
  "리소스는 만들어졌는데 감사 로그 commit 이 실패해 500, 자격증명은 사라짐" 같은 일이 없다.
- record(): 추가 + commit. **예외를 던지지 않는다** (실패하면 rollback 하고 로그만). 실패 경로에서 원래 오류를
  가리지 않고, 성공 경로에서 이미 만든 자격증명(한 번만 보여 줌)을 잃지 않게 하기 위해서다.
값은 컬럼 길이에 맞춰 자른다 (예전엔 긴 actor 가 DB 오류 → 500 이었다).
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditLog

log = logging.getLogger(__name__)
_MAX_ERROR = 2000  # detail.error 길이 제한 (내부 예외 원문은 감사 로그에만 남긴다)


def _clip(v: str, n: int) -> str:
    v = str(v or "-")
    return v if len(v) <= n else v[: n - 1] + "…"


def add(session: AsyncSession, actor: str, action: str, target: str, ok: bool = True, **detail) -> None:
    if isinstance(detail.get("error"), str):
        detail["error"] = _clip(detail["error"], _MAX_ERROR)
    session.add(AuditLog(actor=_clip(actor, 64), action=_clip(action, 64), target=_clip(target, 128), ok=ok,
                         detail=detail))


async def record(session: AsyncSession, actor: str, action: str, target: str, ok: bool = True, **detail) -> bool:
    """감사 로그를 남기고 commit. 실패해도 예외를 던지지 않고 False (로그에 ERROR)."""
    try:
        add(session, actor, action, target, ok, **detail)
        await session.commit()
        return True
    except Exception:  # noqa: BLE001
        log.exception("audit record failed: actor=%r action=%s target=%r ok=%s", actor, action, target, ok)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False
