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
        kw |= {"pool_timeout": s.console_db_timeout,
               "connect_args": {"timeout": s.console_db_timeout, "command_timeout": s.console_db_command_timeout}}
    return kw


engine = create_async_engine(get_settings().console_url, **_engine_kwargs(get_settings().console_url))
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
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
