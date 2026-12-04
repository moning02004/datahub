"""장부(콘솔 메타DB) commit — 결과를 모르는 실패를 다시 확인한다.

COMMIT 이 시간 제한(CONSOLE_DB_COMMAND_TIMEOUT)에 걸리거나 연결이 끊기면, 클라이언트는 실패로 보지만
서버에서는 커밋이 끝났을 수 있다 (느린 디스크에서 WAL fsync 를 기다리다 시간 초과 — 실제로 겪음).
그때 "실패"로 보고 방금 만든 DB·버킷을 지우면 **장부에는 있는데 리소스는 없는** 앱이 된다.

commit_verified(): 그런 실패면 원래 트랜잭션이 끝나기를 기다린 뒤(프로비저닝 advisory 잠금이 풀릴 때까지)
새 세션으로 장부를 확인한다.
- 저장됐으면 성공으로 본다 (예외 없음) → 호출한 쪽은 정리하지 않고 응답(한 번만 보여 줄 자격증명 포함)을 돌려준다
- 저장 안 됐으면 원래 예외를 다시 던진다 → 평소처럼 정리(undo)
- 끝내 확인하지 못하면 CommitUnknown → 호출한 쪽은 **지우지 않고** 남은 리소스로 알린다
  (지웠는데 저장됐으면 리소스를 잃고, 안 지웠는데 저장 안 됐으면 콘솔 밖 리소스로 남을 뿐이다 → 후자가 안전)
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from sqlalchemy import exc as sa_exc
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from . import locks

log = logging.getLogger(__name__)

Check = Callable[[AsyncSession], Awaitable[bool]]


class CommitUnknown(Exception):
    """장부 commit 결과를 확인하지 못함. 만든 리소스는 지우지 말 것."""


def is_ambiguous(e: BaseException) -> bool:
    """결과를 알 수 없는 실패인가 (시간 초과·연결 끊김). 제약 위반 같은 확정 실패는 False."""
    seen: set[int] = set()
    cur: BaseException | None = e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, sa_exc.IntegrityError):
            return False
        if isinstance(cur, (TimeoutError, ConnectionError, OSError)):
            return True
        if isinstance(cur, sa_exc.DBAPIError) and cur.connection_invalidated:
            return True
        if type(cur).__name__ in ("ConnectionDoesNotExistError", "InterfaceError", "ConnectionFailureError"):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


async def _wait_original_finished(s: AsyncSession) -> None:
    """원래 트랜잭션이 쥔 프로비저닝 잠금이 풀릴 때까지 (= commit 또는 abort 가 끝날 때까지) 기다린다.
    한 문장으로 오래 기다리면 command_timeout 에 걸리므로 짧게 여러 번 시도한다."""
    if s.bind.dialect.name != "postgresql":
        return
    deadline = time.monotonic() + get_settings().admin_command_timeout
    while True:
        got = await s.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": locks.ADVISORY_KEY})
        if got:
            return
        if time.monotonic() > deadline:
            raise TimeoutError("원래 트랜잭션이 끝나지 않음")
        await asyncio.sleep(0.5)


async def commit_verified(session: AsyncSession, saved: Check, what: str) -> None:
    """session.commit(). 결과를 모르는 실패면 saved(새 세션) 로 저장 여부를 확인한다 (모듈 설명 참고)."""
    try:
        await session.commit()
        return
    except Exception as e:  # noqa: BLE001
        if not is_ambiguous(e):
            raise
        err = e
    log.warning("장부 commit 결과 불명 (%s): %r — 다시 확인", what, err)
    try:  # 실패한 commit 뒤 세션은 rollback 해야 다시 쓸 수 있다 (연결이 죽었으면 여기서도 실패할 수 있음)
        await session.rollback()
    except Exception:  # noqa: BLE001
        pass
    try:
        async with AsyncSession(bind=session.bind) as check:
            await _wait_original_finished(check)
            ok = await saved(check)
            await check.rollback()  # 확인용 잠금 해제
    except Exception as e2:  # noqa: BLE001
        log.error("장부 commit 결과 확인 실패 (%s): %r", what, e2)
        raise CommitUnknown(f"장부 저장 결과를 확인하지 못했어요 ({what})") from err
    if not ok:
        raise err
    log.warning("장부 commit 은 실제로 성공했음 (%s)", what)
