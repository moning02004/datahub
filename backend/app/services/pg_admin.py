"""관리 대상 Postgres 조작. 콘솔 메타데이터 DB와는 별개 커넥션(슈퍼유저)."""

from contextlib import asynccontextmanager

import asyncpg

from ..config import get_settings
from .naming import pg_ident


@asynccontextmanager
async def connect():
    s = get_settings()
    conn = await asyncpg.connect(
        host=s.pg_host, port=s.pg_port, user=s.pg_superuser, password=s.pg_superpass, database="postgres", timeout=3
    )
    try:
        yield conn
    finally:
        await conn.close()


async def ping() -> bool:
    try:
        async with connect() as c:
            await c.fetchval("SELECT 1")
        return True
    except Exception:
        return False


async def database_sizes() -> dict[str, int]:
    async with connect() as c:
        rows = await c.fetch(
            "SELECT datname, pg_database_size(datname) AS size FROM pg_database "
            "WHERE NOT datistemplate AND datname NOT IN ('postgres', 'console')"
        )
    return {r["datname"]: r["size"] for r in rows}


async def create_app_db(db: str, user: str, password: str) -> None:
    # CREATE DATABASE 는 트랜잭션 안에서 못 돌린다 → 문장 단위 실행
    async with connect() as c:
        await c.execute(f"CREATE ROLE {pg_ident(user)} LOGIN PASSWORD '{password}'")
        await c.execute(f"CREATE DATABASE {pg_ident(db)} OWNER {pg_ident(user)}")
        await c.execute(f"REVOKE ALL ON DATABASE {pg_ident(db)} FROM PUBLIC")


async def drop_app_db(db: str, user: str) -> None:
    async with connect() as c:
        await c.execute(f"DROP DATABASE IF EXISTS {pg_ident(db)} WITH (FORCE)")
        await c.execute(f"DROP ROLE IF EXISTS {pg_ident(user)}")
