"""관리 대상 MySQL 조작 (root)."""

from contextlib import asynccontextmanager

import aiomysql

from ..config import get_settings
from .naming import mysql_host, mysql_ident

SYSTEM_SCHEMAS = ("mysql", "sys", "performance_schema", "information_schema")


@asynccontextmanager
async def connect():
    s = get_settings()
    conn = await aiomysql.connect(
        host=s.mysql_host, port=s.mysql_port, user="root", password=s.mysql_root_password, autocommit=True, connect_timeout=3
    )
    try:
        yield conn
    finally:
        conn.close()


async def ping() -> bool:
    try:
        async with connect() as c, c.cursor() as cur:
            await cur.execute("SELECT 1")
        return True
    except Exception:
        return False


async def database_sizes() -> dict[str, int]:
    async with connect() as c, c.cursor() as cur:
        await cur.execute(
            "SELECT table_schema, COALESCE(SUM(data_length + index_length), 0) "
            "FROM information_schema.tables WHERE table_schema NOT IN %s GROUP BY table_schema",
            (SYSTEM_SCHEMAS,),
        )
        rows = await cur.fetchall()
    return {schema: int(size) for schema, size in rows}


async def create_app_db(db: str, user: str, password: str, host_pattern: str) -> None:
    host = mysql_host(host_pattern)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(
            f"CREATE DATABASE {mysql_ident(db)} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
        )
        await cur.execute(f"CREATE USER '{user}'@'{host}' IDENTIFIED BY '{password}'")
        await cur.execute(f"GRANT ALL PRIVILEGES ON {mysql_ident(db)}.* TO '{user}'@'{host}'")


async def drop_app_db(db: str, user: str, host_pattern: str) -> None:
    host = mysql_host(host_pattern)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'{host}'")
