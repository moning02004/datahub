"""관리 대상 Postgres 조작. 콘솔 메타데이터 DB와는 별개 커넥션(슈퍼유저)."""

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import asyncpg

from ..config import get_settings
from . import progress
from .errors import ResourceExists
from .limits import bounded
from .naming import new_password, pg_ident, pg_scram_verifier


@asynccontextmanager
async def connect(database: str = "postgres"):
    s = get_settings()
    # timeout: 접속(TCP + 인증)까지, command_timeout: 문장 하나 (서버가 멈춰도 무기한 기다리지 않게)
    async with progress.step("Postgres 접속"):
        conn = await asyncpg.connect(
            host=s.pg_host, port=s.pg_port, user=s.pg_superuser, password=s.pg_superpass, database=database,
            timeout=s.external_timeout, command_timeout=s.admin_command_timeout,
        )
    try:
        yield conn
    finally:
        await conn.close()


async def _ping() -> None:
    async with connect() as c:
        await c.fetchval("SELECT 1")


async def ping() -> bool:
    try:
        await bounded(_ping())
        return True
    except Exception:
        return False


async def _database_sizes() -> dict[str, int]:
    async with connect() as c:
        rows = await c.fetch(
            "SELECT datname, pg_database_size(datname) AS size FROM pg_database "
            "WHERE NOT datistemplate AND datname NOT IN ('postgres', 'console')"
        )
    return {r["datname"]: r["size"] for r in rows}


async def database_sizes() -> dict[str, int]:
    """시간 제한(EXTERNAL_TIMEOUT)을 넘으면 TimeoutError."""
    return await bounded(_database_sizes())


# 비밀번호는 평문 대신 SCRAM verifier 로 넘긴다 (naming.pg_scram_verifier — 서버 로그에 평문이 남지 않게)


log = logging.getLogger(__name__)


async def _ensure_absent(c, role: str | None = None, db: str | None = None) -> None:
    """실제 서버에 같은 역할·DB 가 있으면 ResourceExists (콘솔 장부에 없어도). 남의 것을 건드리지 않게 먼저 확인한다."""
    if role and await c.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role):
        raise ResourceExists(f"Postgres 역할 {role} 이(가) 이미 있어요")
    if db and await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", db):
        raise ResourceExists(f"Postgres 데이터베이스 {db} 이(가) 이미 있어요")


def _leftover(e: BaseException, items: list[str]) -> None:
    """정리하지 못한 리소스를 예외에 붙인다 → 라우터가 응답·감사 로그에 '남은 리소스'로 표시."""
    try:
        e.leftover = [*getattr(e, "leftover", []), *items]  # type: ignore[attr-defined]
    except AttributeError:
        pass


async def create_app_db(db: str, user: str, password: str) -> None:
    """앱 소유자 역할 + DB. 중간에 실패하면 이 함수가 만든 것만 지우고 예외를 다시 던진다
    (예전엔 CREATE ROLE 성공 → CREATE DATABASE 실패 시 LOGIN 역할이 남았다).
    CREATE DATABASE 는 트랜잭션 안에서 못 돌린다 → 문장 단위 실행."""
    u, d = pg_ident(user), pg_ident(db)
    async with connect() as c:
        async with progress.step("같은 이름의 역할·DB 가 서버에 있는지 확인"):
            await _ensure_absent(c, role=user, db=db)
        async with progress.step(f"역할 {user} 만들기"):
            await c.execute(f"CREATE ROLE {u} LOGIN PASSWORD '{pg_scram_verifier(password)}'")
        db_created = False
        try:
            async with progress.step(f"CREATE DATABASE {db} (디스크 쓰기가 많아 느릴 수 있음)"):
                await c.execute(f"CREATE DATABASE {d} OWNER {u}")
            db_created = True
            async with progress.step("다른 계정의 접속 권한 회수"):
                await c.execute(f"REVOKE ALL ON DATABASE {d} FROM PUBLIC")
        except BaseException as e:
            left = []
            try:
                if db_created:
                    await c.execute(f"DROP DATABASE IF EXISTS {d} WITH (FORCE)")
            except Exception:  # noqa: BLE001
                log.exception("cleanup: drop database %s", db)
                left.append(f"postgres database {db}")
            try:
                await c.execute(f"DROP ROLE IF EXISTS {u}")
            except Exception:  # noqa: BLE001
                log.exception("cleanup: drop role %s", user)
                left.append(f"postgres role {user}")
            _leftover(e, left)
            raise


async def drop_app_db(db: str, user: str) -> None:
    async with connect() as c:
        await c.execute(f"DROP DATABASE IF EXISTS {pg_ident(db)} WITH (FORCE)")
        await c.execute(f"DROP ROLE IF EXISTS {pg_ident(user)}")


async def create_database(db: str, owner: str) -> None:
    """앱 DB와 같은 설정의 빈 DB (덤프 교체 복원용 임시 DB). 같은 이름이 남아 있으면 지우고 만든다."""
    async with connect() as c:
        await c.execute(f"DROP DATABASE IF EXISTS {pg_ident(db)} WITH (FORCE)")
        await c.execute(f"CREATE DATABASE {pg_ident(db)} OWNER {pg_ident(owner)}")
        await c.execute(f"REVOKE ALL ON DATABASE {pg_ident(db)} FROM PUBLIC")


async def drop_database(db: str) -> None:
    async with connect() as c:
        await c.execute(f"DROP DATABASE IF EXISTS {pg_ident(db)} WITH (FORCE)")


async def create_temp_login(member_of: str) -> tuple[str, str]:
    """덤프 복원용 임시 로그인 역할.

    소유자 역할의 권한은 상속(INHERIT)하지만 소유자로 전환(SET ROLE)은 못 하게 한다 (PG16+ `SET FALSE`).
    소유자로 전환할 수 있으면 덤프가 `ALTER ROLE <소유자> PASSWORD ...` / `ALTER ROLE ... SET search_path` 처럼
    소유자 자신을 바꿀 수 있다 (실제로 재현됨). 임시 역할이 만든 객체는 끝난 뒤 소유자에게 REASSIGN 한다.
    슈퍼유저 세션에서 덤프를 돌리지 않는 이유도 같다."""
    role, pw = f"console_restore_{secrets.token_hex(4)}", new_password()
    # 정리에 실패해도 스스로 만료되도록
    until = (datetime.now(UTC) + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S+00")
    async with connect() as c:
        await c.execute(
            f"CREATE ROLE {pg_ident(role)} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
            f"PASSWORD '{pg_scram_verifier(pw)}' VALID UNTIL '{until}'"
        )
        await c.execute(f"GRANT {pg_ident(member_of)} TO {pg_ident(role)} WITH INHERIT TRUE, SET FALSE")
    return role, pw


async def drop_temp_login(role: str, db: str | None, owner: str) -> None:
    """임시 역할이 만든 객체가 있으면 소유자에게 넘기고 역할을 지운다."""
    if db:
        async with connect(db) as c:
            await c.execute(f"REASSIGN OWNED BY {pg_ident(role)} TO {pg_ident(owner)}")
            await c.execute(f"DROP OWNED BY {pg_ident(role)}")
    async with connect() as c:
        await c.execute(f"DROP ROLE IF EXISTS {pg_ident(role)}")


async def swap_database(new: str, target: str) -> None:
    """new 를 target 이름으로 바꾸고 기존 target 은 지운다. target 의 기존 접속은 끊긴다."""
    old = f"{target}__old"
    n, t, o = pg_ident(new), pg_ident(target), pg_ident(old)
    async with connect() as c:
        await c.execute(f"DROP DATABASE IF EXISTS {o} WITH (FORCE)")
        await c.execute(f"ALTER DATABASE {t} WITH ALLOW_CONNECTIONS false")
        try:
            for attempt in range(20):
                await c.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
                    target,
                )
                try:
                    await c.execute(f"ALTER DATABASE {t} RENAME TO {o}")
                    break
                except asyncpg.ObjectInUseError:
                    if attempt == 19:
                        raise
                    await asyncio.sleep(0.25)
        except Exception:
            await c.execute(f"ALTER DATABASE {t} WITH ALLOW_CONNECTIONS true")
            raise
        try:
            await c.execute(f"ALTER DATABASE {n} RENAME TO {t}")
        except Exception:
            await c.execute(f"ALTER DATABASE {o} RENAME TO {t}")
            await c.execute(f"ALTER DATABASE {t} WITH ALLOW_CONNECTIONS true")
            raise
        await c.execute(f"DROP DATABASE {o} WITH (FORCE)")


async def create_owned_database(db: str, owner: str) -> None:
    """앱 소유자 계정이 소유하는 DB 추가 (서버에 이미 있으면 ResourceExists)."""
    async with connect() as c:
        async with progress.step("같은 이름의 DB 가 서버에 있는지 확인"):
            await _ensure_absent(c, db=db)
        async with progress.step(f"CREATE DATABASE {db} (디스크 쓰기가 많아 느릴 수 있음)"):
            await c.execute(f"CREATE DATABASE {pg_ident(db)} OWNER {pg_ident(owner)}")
        async with progress.step("다른 계정의 접속 권한 회수"):
            await c.execute(f"REVOKE ALL ON DATABASE {pg_ident(db)} FROM PUBLIC")


async def create_login(user: str, password: str) -> None:
    async with connect() as c:
        await _ensure_absent(c, role=user)
        await c.execute(f"CREATE ROLE {pg_ident(user)} LOGIN PASSWORD '{pg_scram_verifier(password)}'")


async def drop_login(user: str) -> None:
    """DB별 권한을 먼저 revoke() 한 뒤에 부른다 (남은 객체·권한이 있으면 실패)."""
    async with connect() as c:
        await c.execute(f"DROP ROLE IF EXISTS {pg_ident(user)}")


_KINDS = ("TABLES", "SEQUENCES", "FUNCTIONS")


async def grant(db: str, owner: str, user: str, role: str) -> None:
    """DB 하나에 권한 부여 (public 스키마, 앞으로 만들 객체 포함). 이미 있던 권한은 먼저 지운다.
    readonly = SELECT, full = 읽기·쓰기·테이블 만들기."""
    await revoke(db, owner, user)
    d, o, u = pg_ident(db), pg_ident(owner), pg_ident(user)
    async with connect() as c:
        await c.execute(f"GRANT CONNECT ON DATABASE {d} TO {u}")
    async with connect(db) as c:
        if role == "full":
            await c.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {u}")
            await c.execute(f"GRANT ALL ON ALL TABLES IN SCHEMA public TO {u}")
            await c.execute(f"GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO {u}")
            await c.execute(f"GRANT ALL ON ALL FUNCTIONS IN SCHEMA public TO {u}")
            for k in _KINDS:
                await c.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {o} IN SCHEMA public GRANT ALL ON {k} TO {u}")
        else:
            await c.execute(f"GRANT USAGE ON SCHEMA public TO {u}")
            await c.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {u}")
            await c.execute(f"GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO {u}")
            await c.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {o} IN SCHEMA public GRANT SELECT ON TABLES TO {u}")
            await c.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {o} IN SCHEMA public GRANT SELECT ON SEQUENCES TO {u}")


async def revoke(db: str, owner: str, user: str) -> None:
    """DB 하나에서 권한을 모두 지운다. 계정이 그 DB에 만든 객체는 소유자에게 넘긴다."""
    d, o, u = pg_ident(db), pg_ident(owner), pg_ident(user)
    async with connect() as c:
        if not await c.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", user):
            return
        await c.execute(f"REVOKE ALL ON DATABASE {d} FROM {u}")
        # 예전(다중 DB 전) '전체 권한' 계정은 소유자 역할 멤버였다 → 정리
        if await c.fetchval("SELECT pg_has_role($1, $2, 'MEMBER') AND $1 <> $2", user, owner):
            await c.execute(f"REVOKE {o} FROM {u}")
    async with connect(db) as c:
        # 주의: DROP OWNED 는 쓰지 않는다 — 다른 DB 의 CONNECT 권한(공유 객체)까지 지워 버린다
        await c.execute(f"REASSIGN OWNED BY {u} TO {o}")  # 이 DB 에서 만든 객체는 소유자에게
        for k in _KINDS:
            await c.execute(f"REVOKE ALL ON ALL {k} IN SCHEMA public FROM {u}")
            await c.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {o} IN SCHEMA public REVOKE ALL ON {k} FROM {u}")
        await c.execute(f"REVOKE ALL ON SCHEMA public FROM {u}")


async def purge(db: str, owner: str, user: str) -> None:
    """계정 삭제 직전: 이 DB 에서 계정의 객체는 소유자에게 넘기고 남은 권한을 모두 지운다 (DROP OWNED).
    DROP OWNED 는 모든 DB 의 CONNECT 도 지우므로 계정을 지울 때만 쓴다."""
    o, u = pg_ident(owner), pg_ident(user)
    async with connect() as c:
        if not await c.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", user):
            return
    async with connect(db) as c:
        await c.execute(f"REASSIGN OWNED BY {u} TO {o}")
        await c.execute(f"DROP OWNED BY {u}")
        for k in _KINDS:
            await c.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {o} IN SCHEMA public REVOKE ALL ON {k} FROM {u}")


async def set_password(user: str, password: str) -> None:
    async with connect() as c:
        await c.execute(f"ALTER ROLE {pg_ident(user)} PASSWORD '{pg_scram_verifier(password)}'")




async def harden() -> None:
    """기동 시: 앱 계정이 콘솔 메타DB·postgres·관리자 기본 DB 에 접속하지 못하게 PUBLIC CONNECT 회수.
    (DB 이름·역할 이름 목록은 PG 카탈로그 특성상 숨길 수 없다)"""
    s = get_settings()
    console = s.console_url.rsplit("/", 1)[-1].split("?")[0]
    async with connect() as c:
        for db in {console, "postgres", "template1", s.pg_superuser}:
            if await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", db):
                await c.execute(f'REVOKE CONNECT, TEMPORARY ON DATABASE "{db.replace(chr(34), "")}" FROM PUBLIC')


async def ensure_console_role(user: str, password: str) -> None:
    """콘솔 메타DB 전용 역할: 로그인만 되는 일반 역할 (SUPERUSER·CREATEDB·CREATEROLE 없음).
    기동할 때마다 속성과 비밀번호(.env 의 CONSOLE_DB_PASSWORD)를 맞춘다 — 비밀번호를 바꾸면 재시작만 하면 된다."""
    u = pg_ident(user)
    attrs = f"LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{pg_scram_verifier(password)}'"
    async with connect() as c:
        exists = await c.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", user)
        await c.execute(f"{'ALTER' if exists else 'CREATE'} ROLE {u} {attrs}")


async def console_role_in_ledger(db: str, user: str) -> bool:
    """CONSOLE_DB_USER 가 콘솔 장부(db_users)에 있는 앱 계정 이름이면 True.
    ensure_console_role 은 같은 이름의 역할 속성·비밀번호를 덮어쓰고 console DB 소유자로 만든다 → 앱 계정을 빼앗지 않게
    기동 전에 확인한다 (새 앱은 console- 접두어 예약으로 막히지만, 운영자가 설정을 기존 앱 계정 이름으로 바꾸는 경우)."""
    async with connect() as c:
        if not await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", db):
            return False  # 첫 기동: 장부가 아직 없다
    async with connect(db) as c:
        if not await c.fetchval("SELECT to_regclass('public.db_users') IS NOT NULL"):
            return False
        return bool(await c.fetchval("SELECT 1 FROM public.db_users WHERE username = $1", user))


_ALTER_KIND = {"r": "TABLE", "p": "TABLE", "f": "FOREIGN TABLE", "v": "VIEW", "m": "MATERIALIZED VIEW", "S": "SEQUENCE"}


async def adopt_console_database(db: str, owner: str) -> list[str]:
    """console DB 와 그 안의 객체(예전에 슈퍼유저로 만든 테이블·시퀀스)를 전용 역할 소유로 옮긴다.
    REASSIGN OWNED BY <부트스트랩 슈퍼유저> 는 시스템 객체 때문에 실패하므로 public 스키마 객체를 하나씩 옮긴다.
    컬럼에 딸린 시퀀스(serial/identity)는 테이블을 옮기면 같이 옮겨진다. 옮긴 객체 이름 목록을 돌려준다."""
    d, o = pg_ident(db), pg_ident(owner)
    async with connect() as c:
        if await c.fetchval("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = $1", db) != owner:
            await c.execute(f"ALTER DATABASE {d} OWNER TO {o}")
    moved = []
    async with connect(db) as c:
        rows = await c.fetch(
            "SELECT c.relname, c.relkind::text AS relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "  # "char" 은 asyncpg 에서 bytes
            "WHERE n.nspname = 'public' AND c.relkind IN ('r','p','f','v','m','S') AND pg_get_userbyid(c.relowner) <> $1 "
            "AND NOT (c.relkind = 'S' AND EXISTS (SELECT 1 FROM pg_depend dep WHERE dep.objid = c.oid AND dep.deptype IN ('a','i'))) "
            "ORDER BY c.relkind DESC, c.relname",  # 테이블 먼저 (딸린 시퀀스가 따라감)
            owner,
        )
        for r in rows:
            try:
                ident = pg_ident(r["relname"])
            except ValueError:
                log.warning("console DB: 이름이 예상과 달라 소유권을 옮기지 않음: %r", r["relname"])
                continue
            await c.execute(f"ALTER {_ALTER_KIND[r['relkind']]} public.{ident} OWNER TO {o}")
            moved.append(r["relname"])
    return moved


async def superuser_reachable_from_anywhere() -> bool:
    """pg_hba 에서 슈퍼유저가 아무 주소에서나 비밀번호로 접속할 수 있으면 True (첫 번째로 맞는 규칙 기준)."""
    su = get_settings().pg_superuser
    async with connect() as c:
        rows = await c.fetch(
            "SELECT type, user_name, address, netmask, auth_method FROM pg_hba_file_rules "
            "WHERE error IS NULL ORDER BY rule_number"
        )
    for r in rows:
        if r["type"] not in ("host", "hostssl", "hostnossl"):
            continue
        users = r["user_name"] or []
        if not ("all" in users or su in users):
            continue
        if r["address"] in ("samenet", "samehost"):
            continue
        if r["address"] == "all" or r["netmask"] in ("0.0.0.0", "::"):
            return r["auth_method"] != "reject"
    return False


async def sweep_temp_logins() -> list[str]:
    """기동 시: 이전 프로세스가 정리하지 못한 덤프 복원용 임시 역할 삭제 (이 시점엔 진행 중인 복원이 없다)."""
    async with connect() as c:
        roles = [r["rolname"] for r in await c.fetch("SELECT rolname FROM pg_roles WHERE rolname LIKE 'console\\_restore\\_%'")]
        dbs = [r["datname"] for r in await c.fetch("SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn")]
    for role in roles:
        for db in dbs:
            try:
                async with connect(db) as c:
                    await c.execute(f"REASSIGN OWNED BY {pg_ident(role)} TO {pg_ident(get_settings().pg_superuser)}")
                    await c.execute(f"DROP OWNED BY {pg_ident(role)}")
            except Exception:
                pass
        async with connect() as c:
            await c.execute(f"DROP ROLE IF EXISTS {pg_ident(role)}")
    return roles
