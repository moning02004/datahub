"""프로비저닝 직렬화.

같은 이름을 동시에 등록하면(더블클릭·재시도) 진 요청이 이긴 요청의 리소스를 정리(삭제)할 수 있다.
RustFS 는 이미 내 버킷인 이름의 CreateBucket 을 오류 없이 성공시키므로, 진 요청도 "만들었다"고 믿고
undo 를 쌓았다가 장부 commit(이름 유니크) 실패 때 이긴 요청의 버킷을 지웠다 (실제로 재현됨).

관리자 1명이 쓰는 콘솔이라 리소스를 만드는 작업(앱 등록·DB/계정/버킷 추가)을 통째로 한 줄로 세운다.
- 프로세스 안: asyncio.Lock
- 프로세스 사이(uvicorn 워커 여러 개, api 두 대): Postgres pg_advisory_xact_lock — 장부 트랜잭션이
  commit/rollback 될 때 풀린다. 그래서 외부 리소스 정리(undo)는 rollback 전에 한다.
"""

import asyncio
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from . import progress

_lock = asyncio.Lock()
ADVISORY_KEY = 0x0DA7AC0  # data-console 프로비저닝 (임의의 고정값)


@asynccontextmanager
async def provisioning(session: AsyncSession):
    # 진행 단계: 다른 작업(앱 등록·덤프 교체 등)이 잠금을 쥐고 있으면 여기서 기다린다 → 화면에 보이게
    async with progress.step("차례 기다리기 (다른 생성 작업이 끝날 때까지)"):
        await _lock.acquire()
        try:
            if session.bind.dialect.name == "postgresql":
                await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": ADVISORY_KEY})
        except BaseException:
            _lock.release()
            raise
    try:
        yield
    except BaseException:
        # 409 등으로 빠져나갈 때 세션 정리(요청 끝)까지 기다리지 않고 바로 잠금을 푼다
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        _lock.release()
