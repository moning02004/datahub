"""관리 대상 MySQL 조작 (root)."""

import secrets
from contextlib import asynccontextmanager

import aiomysql

from ..config import get_settings
from .naming import mysql_host, mysql_ident, new_password

SYSTEM_SCHEMAS = ("mysql", "sys", "performance_schema", "information_schema")
_DB_OPTIONS = "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"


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
    # 테이블이 없는 DB도 나오도록 schemata 기준. (튜플 파라미터는 최신 PyMySQL 에서 안 됨 → 자리표시자 나열)
    marks = ", ".join(["%s"] * len(SYSTEM_SCHEMAS))
    async with connect() as c, c.cursor() as cur:
        await cur.execute(
            "SELECT s.schema_name, COALESCE(SUM(t.data_length + t.index_length), 0) "
            "FROM information_schema.schemata s "
            "LEFT JOIN information_schema.tables t ON t.table_schema = s.schema_name "
            f"WHERE s.schema_name NOT IN ({marks}) GROUP BY s.schema_name",
            SYSTEM_SCHEMAS,
        )
        rows = await cur.fetchall()
    return {schema: int(size) for schema, size in rows}


async def create_app_db(db: str, user: str, password: str, host_pattern: str) -> None:
    host = mysql_host(host_pattern)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"CREATE DATABASE {mysql_ident(db)} {_DB_OPTIONS}")
        await cur.execute(f"CREATE USER '{user}'@'{host}' IDENTIFIED BY '{password}'")
        await cur.execute(f"GRANT ALL PRIVILEGES ON {mysql_ident(db)}.* TO '{user}'@'{host}'")


async def drop_app_db(db: str, user: str, host_pattern: str) -> None:
    host = mysql_host(host_pattern)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'{host}'")


async def recreate_database(db: str) -> None:
    """DB를 비운다(DROP + CREATE). DB 단위 GRANT 는 mysql.db 에 이름으로 남아 있어 그대로 유지된다."""
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")
        await cur.execute(f"CREATE DATABASE {mysql_ident(db)} {_DB_OPTIONS}")


async def drop_database(db: str) -> None:
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")


async def create_temp_user(dbs: list[str]) -> tuple[str, str]:
    """덤프 복원용 임시 유저. 지정한 DB에만 권한이 있다 (root 로 덤프를 돌리지 않기 위해)."""
    user, pw = f"console_restore_{secrets.token_hex(4)}", new_password()
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"CREATE USER '{user}'@'%' IDENTIFIED BY '{pw}'")
        for db in dbs:
            await cur.execute(f"GRANT ALL PRIVILEGES ON {mysql_ident(db)}.* TO '{user}'@'%'")
        # 덤프의 DEFINER 를 앱 유저로 바꿔 쓰려면 필요 (8.2+). 바꿔 쓰기는 dump_parse.mysql_prepare 가 강제한다.
        await cur.execute(f"GRANT SET_ANY_DEFINER ON *.* TO '{user}'@'%'")
    return user, pw


async def drop_temp_user(user: str) -> None:
    mysql_ident(user)  # 형식 검증 (따옴표 안에 넣기 전)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'%'")


async def objects_defined_by(db: str, user: str) -> list[str]:
    """db 안에서 user@'%' 를 정의자로 가진 뷰·트리거·루틴·이벤트 이름."""
    definer = f"{user}@%"
    async with connect() as c, c.cursor() as cur:
        await cur.execute(
            "SELECT CONCAT('view ', table_name) FROM information_schema.views WHERE table_schema=%s AND definer=%s "
            "UNION ALL SELECT CONCAT('trigger ', trigger_name) FROM information_schema.triggers WHERE trigger_schema=%s AND definer=%s "
            "UNION ALL SELECT CONCAT(LOWER(routine_type), ' ', routine_name) FROM information_schema.routines WHERE routine_schema=%s AND definer=%s "
            "UNION ALL SELECT CONCAT('event ', event_name) FROM information_schema.events WHERE event_schema=%s AND definer=%s",
            (db, definer) * 4,
        )
        return [r[0] for r in await cur.fetchall()]


async def create_owned_database(db: str, owner: str, host_pattern: str) -> None:
    """앱 소유자 계정이 전체 권한을 갖는 DB 추가 (이미 있으면 실패)."""
    host = mysql_host(host_pattern)
    mysql_ident(owner)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"CREATE DATABASE {mysql_ident(db)} {_DB_OPTIONS}")
        await cur.execute(f"GRANT ALL PRIVILEGES ON {mysql_ident(db)}.* TO '{owner}'@'{host}'")


async def create_login(user: str, password: str, host_pattern: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"CREATE USER '{user}'@'{mysql_host(host_pattern)}' IDENTIFIED BY '{password}'")


async def grant(db: str, user: str, host_pattern: str, role: str) -> None:
    """DB 하나에 권한 부여. readonly = SELECT·SHOW VIEW, full = 그 DB 전체 권한. 이미 있던 권한은 먼저 지운다."""
    await revoke(db, user, host_pattern)
    privs = "ALL PRIVILEGES" if role == "full" else "SELECT, SHOW VIEW"
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"GRANT {privs} ON {mysql_ident(db)}.* TO '{user}'@'{mysql_host(host_pattern)}'")


async def revoke(db: str, user: str, host_pattern: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        try:
            await cur.execute(f"REVOKE ALL PRIVILEGES ON {mysql_ident(db)}.* FROM '{user}'@'{mysql_host(host_pattern)}'")
        except aiomysql.Error as e:
            if e.args and e.args[0] in (1141, 1147):  # 그런 권한 없음
                return
            raise


async def set_password(user: str, host_pattern: str, password: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"ALTER USER '{user}'@'{mysql_host(host_pattern)}' IDENTIFIED BY '{password}'")


async def drop_login(user: str, host_pattern: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'{mysql_host(host_pattern)}'")


async def sweep_temp_users() -> list[str]:
    """기동 시: 정리되지 못한 덤프 복원용 임시 유저 삭제 (SET_ANY_DEFINER 를 가진 채 남지 않도록)."""
    async with connect() as c, c.cursor() as cur:
        await cur.execute("SELECT user, host FROM mysql.user WHERE user LIKE 'console\\_restore\\_%'")
        rows = await cur.fetchall()
        for user, host in rows:
            mysql_ident(user)
            await cur.execute(f"DROP USER IF EXISTS '{user}'@'{mysql_host(host)}'")
    return [u for u, _ in rows]
