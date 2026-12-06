from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings

def _engine_kwargs(url: str) -> dict:
    """메타DB 엔진 옵션. 시간 제한이 없으면 Postgres 가 멈췄을 때 /apps·로그인까지 무기한(60초+) 무응답이었다."""
    s = get_settings()
    kw: dict = {"pool_pre_ping": True}
    if url.startswith("postgresql+asyncpg"):
        # timeout: 접속(TCP+인증), command_timeout: 문장 하나(pre-ping 포함), pool_timeout: 풀이 꽉 찼을 때 기다리는 시간
        # synchronous_commit=off: 장부 COMMIT 이 WAL fsync 를 기다리지 않는다. 느린 디스크(HDD)에서 COMMIT 하나가
        # 10초를 넘겨 시간 초과 → 방금 만든 리소스를 지우던 문제. 서버가 갑자기 꺼지면 마지막 1초 미만의 장부 기록을
        # 잃을 수 있지만 깨지지는 않는다 (장부는 원본이 아니다 — 실제 상태는 각 서비스). 이 연결에만 적용, 앱 DB 는 그대로
        kw |= {"pool_timeout": s.console_db_timeout,
               "connect_args": {"timeout": s.console_db_timeout, "command_timeout": s.console_db_command_timeout,
                                "server_settings": {"synchronous_commit": "off"}}}
    return kw


engine = create_async_engine(get_settings().console_url, **_engine_kwargs(get_settings().console_url))
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        from .services import app_settings  # 순환 import 피하기
        await app_settings.refresh_if_stale(session)  # 화면에서 바꾼 주소 설정 (30초마다)
        yield session


async def init_db() -> None:
    """콘솔 메타DB 를 최신 스키마로 (alembic upgrade head). 기동할 때마다 실행해도 안전하다."""
    async with engine.begin() as conn:
        await conn.run_sync(run_migrations)


def run_migrations(sync_conn, revision: str = "head") -> None:
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.attributes["connection"] = sync_conn
    command.upgrade(cfg, revision)
