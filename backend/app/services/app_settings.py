"""화면에서 바꾸는 콘솔 설정 (콘솔 DB settings 테이블). 재시작 없이 바로 적용된다.

저장한 값이 없으면 환경변수(.env)의 값을 기본으로 쓴다 → 처음 배포는 .env 로, 그 뒤는 설정 화면에서.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models import Setting

VERSION_DAYS = "bucket_version_days"
MAX_VERSION_DAYS = 3650


async def _get(session: AsyncSession, key: str):
    row = await session.scalar(select(Setting).where(Setting.key == key))
    return None if row is None else row.value.get("v")


async def version_days(session: AsyncSession) -> int:
    """버저닝 버킷의 이전 버전 보관 일수 (0 = 계속 보관)."""
    v = await _get(session, VERSION_DAYS)
    return int(v) if isinstance(v, int) else get_settings().bucket_version_days


async def set_value(session: AsyncSession, key: str, value) -> None:
    """같은 트랜잭션에 넣기만 한다 (commit 은 호출한 쪽)."""
    row = await session.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        session.add(Setting(key=key, value={"v": value}))
    else:
        row.value = {"v": value}
