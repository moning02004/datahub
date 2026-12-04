"""관리 대상 MySQL 조작 (root).

aiomysql 의 connect_timeout 은 TCP 연결에만 걸리고 핸드셰이크·쿼리에는 제한이 없다 (서버가 멈추면 무기한 대기).
그래서 접속은 asyncio.wait_for 로 감싸고, 공개 함수는 모두 @_limited 로 전체 시간을 제한한다.
"""

import asyncio
import functools
import logging
import secrets
from contextlib import asynccontextmanager

import aiomysql

from ..config import get_settings
from . import progress
from .errors import ResourceExists
from .limits import bounded
from .naming import mysql_host, mysql_ident, new_password

SYSTEM_SCHEMAS = ("mysql", "sys", "performance_schema", "information_schema")
_DB_OPTIONS = "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"


@asynccontextmanager
async def connect():
    s = get_settings()
    async with progress.step("MySQL 접속"):
        conn = await asyncio.wait_for(aiomysql.connect(
            host=s.mysql_host, port=s.mysql_port, user="root", password=s.mysql_root_password, autocommit=True,
            connect_timeout=s.external_timeout,
        ), s.external_timeout)
    try:
        yield conn
    finally:
        conn.close()


def _limited(fn):
    """관리 작업 전체 시간 제한 (ADMIN_COMMAND_TIMEOUT). 넘으면 TimeoutError, 연결은 connect() 의 finally 가 닫는다."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await bounded(fn(*args, **kwargs), get_settings().admin_command_timeout)
        except TimeoutError as e:
            # 취소된 함수가 정리하다 남긴 리소스 목록(CancelledError.leftover)을 바깥 TimeoutError 로 옮긴다
            left = getattr(e.__cause__, "leftover", None) or getattr(e.__context__, "leftover", None)
            if left:
                e.leftover = [*getattr(e, "leftover", []), *left]  # type: ignore[attr-defined]
            raise

    return wrapper


async def _ping() -> None:
    async with connect() as c, c.cursor() as cur:
        await cur.execute("SELECT 1")


async def ping() -> bool:
    try:
        await bounded(_ping())
        return True
    except Exception:
        return False


async def database_sizes() -> dict[str, int]:
    """시간 제한(EXTERNAL_TIMEOUT)을 넘으면 TimeoutError."""
    return await bounded(_database_sizes())


async def _database_sizes() -> dict[str, int]:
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


log = logging.getLogger(__name__)


async def _ensure_absent(cur, user: str | None = None, db: str | None = None) -> None:
    """실제 서버에 같은 DB·유저(어느 host 든)가 있으면 ResourceExists."""
    if db:
        await cur.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name = %s", (db,))
        if await cur.fetchone():
            raise ResourceExists(f"MySQL 데이터베이스 {db} 이(가) 이미 있어요")
    if user:
        await cur.execute("SELECT 1 FROM mysql.user WHERE user = %s", (user,))
        if await cur.fetchone():
            raise ResourceExists(f"MySQL 유저 {user} 이(가) 이미 있어요")


@_limited
async def create_app_db(db: str, user: str, password: str, host_pattern: str) -> None:
    """앱 DB + 소유 유저. 중간에 실패하면 이 함수가 만든 것만 지우고 예외를 다시 던진다."""
    host = mysql_host(host_pattern)
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        async with progress.step("같은 이름의 유저·DB 가 서버에 있는지 확인"):
            await _ensure_absent(cur, user=user, db=db)
        async with progress.step(f"CREATE DATABASE {db}"):
            await cur.execute(f"CREATE DATABASE {mysql_ident(db)} {_DB_OPTIONS}")
        user_created = False
        try:
            async with progress.step(f"유저 {user} 만들기"):
                await cur.execute(f"CREATE USER '{user}'@'{host}' IDENTIFIED BY '{password}'")
            user_created = True
            async with progress.step("DB 권한 주기"):
                await cur.execute(f"GRANT ALL PRIVILEGES ON {mysql_ident(db)}.* TO '{user}'@'{host}'")
        except BaseException as e:
            steps = [(f"mysql user {user}", f"DROP USER IF EXISTS '{user}'@'{host}'")] if user_created else []
            steps.append((f"mysql database {db}", f"DROP DATABASE IF EXISTS {mysql_ident(db)}"))
            left = []
            for label, sql in steps:
                try:
                    # 정리에도 짧은 시간 제한: @_limited 가 시간 초과로 취소하면 이 블록이 돌고, wait_for 는 이 블록이
                    # 끝날 때까지 기다린다. MySQL 이 멈춘 채면 프로비저닝 잠금을 쥔 채 무기한 대기했다 (N6)
                    await asyncio.wait_for(cur.execute(sql), get_settings().external_timeout)
                except Exception:  # noqa: BLE001
                    log.exception("cleanup: %s", label)
                    left.append(label)
            try:
                e.leftover = [*getattr(e, "leftover", []), *left]  # type: ignore[attr-defined]
            except AttributeError:
                pass
            raise


@_limited
async def drop_app_db(db: str, user: str, host_pattern: str) -> None:
    host = mysql_host(host_pattern)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'{host}'")


@_limited
async def recreate_database(db: str) -> None:
    """DB를 비운다(DROP + CREATE). DB 단위 GRANT 는 mysql.db 에 이름으로 남아 있어 그대로 유지된다."""
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")
        await cur.execute(f"CREATE DATABASE {mysql_ident(db)} {_DB_OPTIONS}")


@_limited
async def drop_database(db: str) -> None:
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {mysql_ident(db)}")


@_limited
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


@_limited
async def drop_temp_user(user: str) -> None:
    mysql_ident(user)  # 형식 검증 (따옴표 안에 넣기 전)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'%'")


@_limited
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


@_limited
async def create_owned_database(db: str, owner: str, host_pattern: str) -> None:
    """앱 소유자 계정이 전체 권한을 갖는 DB 추가 (서버에 이미 있으면 ResourceExists)."""
    host = mysql_host(host_pattern)
    mysql_ident(owner)
    async with connect() as c, c.cursor() as cur:
        async with progress.step("같은 이름의 DB 가 서버에 있는지 확인"):
            await _ensure_absent(cur, db=db)
        async with progress.step(f"CREATE DATABASE {db}"):
            await cur.execute(f"CREATE DATABASE {mysql_ident(db)} {_DB_OPTIONS}")
        async with progress.step("소유자 계정에 권한 주기"):
            await cur.execute(f"GRANT ALL PRIVILEGES ON {mysql_ident(db)}.* TO '{owner}'@'{host}'")


@_limited
async def create_login(user: str, password: str, host_pattern: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        await _ensure_absent(cur, user=user)
        await cur.execute(f"CREATE USER '{user}'@'{mysql_host(host_pattern)}' IDENTIFIED BY '{password}'")


@_limited
async def grant(db: str, user: str, host_pattern: str, role: str) -> None:
    """DB 하나에 권한 부여. readonly = SELECT·SHOW VIEW, full = 그 DB 전체 권한. 이미 있던 권한은 먼저 지운다."""
    await revoke(db, user, host_pattern)
    privs = "ALL PRIVILEGES" if role == "full" else "SELECT, SHOW VIEW"
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"GRANT {privs} ON {mysql_ident(db)}.* TO '{user}'@'{mysql_host(host_pattern)}'")


@_limited
async def revoke(db: str, user: str, host_pattern: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        try:
            await cur.execute(f"REVOKE ALL PRIVILEGES ON {mysql_ident(db)}.* FROM '{user}'@'{mysql_host(host_pattern)}'")
        except aiomysql.Error as e:
            if e.args and e.args[0] in (1141, 1147):  # 그런 권한 없음
                return
            raise


@_limited
async def set_password(user: str, host_pattern: str, password: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"ALTER USER '{user}'@'{mysql_host(host_pattern)}' IDENTIFIED BY '{password}'")


@_limited
async def drop_login(user: str, host_pattern: str) -> None:
    mysql_ident(user)
    async with connect() as c, c.cursor() as cur:
        await cur.execute(f"DROP USER IF EXISTS '{user}'@'{mysql_host(host_pattern)}'")


@_limited
async def root_from_anywhere() -> bool:
    """root 의 접속 허용 호스트에 와일드카드(% _)가 있으면 True.
    root@'%' 는 내부망 어디서나, root@'172.30.30.%' 같은 대역도 게이트웨이(.1)·포트 전달 프록시를 거친 호스트 경유
    연결을 허용한다 → api 고정 IP(CONSOLE_API_IP) 하나로 제한해야 한다."""
    async with connect() as c, c.cursor() as cur:
        await cur.execute("SELECT 1 FROM mysql.user WHERE user = 'root' AND (host LIKE '%\\%%' OR host LIKE '%\\_%')")
        return bool(await cur.fetchone())


@_limited
async def sweep_temp_users() -> list[str]:
    """기동 시: 정리되지 못한 덤프 복원용 임시 유저 삭제 (SET_ANY_DEFINER 를 가진 채 남지 않도록)."""
    async with connect() as c, c.cursor() as cur:
        await cur.execute("SELECT user, host FROM mysql.user WHERE user LIKE 'console\\_restore\\_%'")
        rows = await cur.fetchall()
        for user, host in rows:
            mysql_ident(user)
            await cur.execute(f"DROP USER IF EXISTS '{user}'@'{mysql_host(host)}'")
    return [u for u, _ in rows]
