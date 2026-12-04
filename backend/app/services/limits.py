"""외부 서비스 호출 시간 제한.

Postgres·MySQL·RustFS 중 하나가 멈춰도(docker pause, 네트워크 끊김) 콘솔 화면이 같이 멈추지 않도록
화면 요청 경로의 조회는 전부 여기를 거친다. 실패·시간 초과는 None("측정 불가")으로 돌려준다 — 0 으로 보이면
"비어 있다"로 오해하기 때문이다.
"""

import asyncio
import inspect
import logging
import time
from collections.abc import Awaitable, Iterable
from typing import TypeVar

from ..config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T")


async def bounded(aw: Awaitable[T], seconds: float | None = None) -> T:
    """시간 제한(기본 EXTERNAL_TIMEOUT)을 넘으면 TimeoutError."""
    return await asyncio.wait_for(aw, seconds if seconds is not None else get_settings().external_timeout)


async def measure(aw: Awaitable[T], what: str, seconds: float | None = None,
                  deadline: float | None = None) -> T | None:
    """조회 실패·시간 초과면 None (로그만 남김).
    deadline(time.monotonic 기준)을 주면 **실제로 시작할 때** 남은 시간만큼만 기다린다 — gather_limited 로 줄 서 있다가
    늦게 시작한 조회도 같은 마감을 지킨다 (버킷마다 5초씩 따로 걸면 ⌈버킷 수/8⌉×5초까지 늘어났다)."""
    if deadline is not None:
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            if inspect.iscoroutine(aw):
                aw.close()  # 시작도 안 한 조회 (스레드를 띄우지 않는다)
            log.warning("측정 불가 %s: 마감 지남", what)
            return None
    try:
        return await bounded(aw, seconds)
    except Exception as e:  # noqa: BLE001
        log.warning("측정 불가 %s: %r", what, e)
        return None


async def gather_limited(aws: Iterable[Awaitable[T]], limit: int = 8) -> list[T]:
    """동시에 limit 개까지만 실행하는 asyncio.gather (버킷이 많을 때 스레드 풀을 다 쓰지 않도록)."""
    sem = asyncio.Semaphore(limit)

    async def one(aw):
        async with sem:
            return await aw

    return list(await asyncio.gather(*(one(aw) for aw in aws)))
