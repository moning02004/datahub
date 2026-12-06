"""앱의 데이터베이스와 계정.

- DB 추가: 엔진은 앱의 엔진 그대로 (섞지 않는다). 소유자 계정이 소유.
- 계정: 로그인 하나 + DB별 권한(readonly / full). 권한 변경은 DB 단위 GRANT/REVOKE.
- 비밀번호는 응답에 한 번만.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import App, Database, DbGrant, DbUser
from ..schemas import DatabaseCreate, DatabaseOut, DbUserCreate, DbUserSecret, GrantIn, GrantsUpdate
from ..services import ledger, locks, mysql_admin, naming, pg_admin, progress
from ..services.errors import ResourceExists

router = APIRouter(prefix="/apps/{name}")


# ------------------------------------------------------------------ 공통

async def _app(session: AsyncSession, name: str) -> App:
    app = await session.scalar(
        select(App).where(App.name == name).options(
            selectinload(App.databases),
            selectinload(App.db_users).selectinload(DbUser.grants).selectinload(DbGrant.database),
        )
    )
    if not app:
        raise HTTPException(404, "app not found")
    if app.db_engine not in ("postgres", "mysql"):
        raise HTTPException(400, "이 앱에는 데이터베이스가 없어요")
    return app


def _user(app: App, username: str) -> DbUser:
    u = next((u for u in app.db_users if u.username == username), None)
    if not u:
        raise HTTPException(404, "이 앱의 계정이 아니에요")
    return u


def _host(app: App, u: DbUser | None = None) -> str:
    return (u.host_pattern if u else None) or get_settings().app_host_pattern


def _resolve(app: App, grants: list[GrantIn]) -> dict[str, str]:
    """요청한 권한 → {db 이름: role}. 이 앱의 DB만, 같은 DB 중복 불가."""
    names = {d.name for d in app.databases}
    out: dict[str, str] = {}
    for g in grants:
        if g.database not in names:
            raise HTTPException(400, f"이 앱의 데이터베이스가 아니에요: {g.database}")
        if g.database in out:
            raise HTTPException(422, f"같은 데이터베이스가 두 번 있어요: {g.database}")
        out[g.database] = g.role
    return out


def _env(engine: str, app_name: str, user: str, pw: str, dbs: list[str]) -> dict[str, str]:
    """접속 정보. 첫 DB 는 DATABASE_URL/DB_NAME, 나머지는 _<용도> 접미사."""
    s, base = get_settings(), naming.db_name(app_name)
    env: dict[str, str] = {}
    if engine == "mysql":
        env |= {"DB_HOST": s.db_public_host, "DB_PORT": str(s.db_public_mysql_port), "DB_USER": user, "DB_PASSWORD": pw}
    for i, db in enumerate(dbs):
        tag = "" if i == 0 else "_" + (db[len(base) + 1:] if db.startswith(base + "_") else db).upper()
        if engine == "postgres":
            env[f"DATABASE_URL{tag}"] = f"postgres://{user}:{pw}@{s.db_public_host}:{s.db_public_pg_port}/{db}"
        else:
            env[f"DB_NAME{tag}"] = db
    return env


async def _grant(engine: str, app_name: str, user: str, host: str | None, db: str, role: str) -> None:
    """engine·app_name 은 ORM 객체 대신 값으로 받는다 (실패 정리 경로에서 만료된 객체를 건드리지 않게)."""
    owner = naming.db_name(app_name)
    if engine == "postgres":
        await pg_admin.grant(db, owner, user, role)
    else:
        await mysql_admin.grant(db, user, host or get_settings().app_host_pattern, role)


async def _revoke(engine: str, app_name: str, user: str, host: str | None, db: str) -> None:
    owner = naming.db_name(app_name)
    if engine == "postgres":
        await pg_admin.revoke(db, owner, user)
    else:
        await mysql_admin.revoke(db, user, host or get_settings().app_host_pattern)


# ------------------------------------------------------------------ 데이터베이스

@router.post("/databases", response_model=DatabaseOut, status_code=201)
async def add_database(
    name: str, body: DatabaseCreate, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    async with locks.provisioning(session):
        app = await _app(session, name)
        # commit 실패 후엔 ORM 속성 접근이 PendingRollbackError → except 에서 쓸 값은 try 전에 꺼낸다
        app_name, engine = app.name, app.db_engine
        db = naming.extra_db_name(app_name, body.suffix)
        if len(db) > 63:
            raise HTTPException(422, "DB 이름이 너무 길어요. 용도를 더 짧게 지어 주세요")
        if await session.scalar(select(Database).where(Database.name == db)):
            raise HTTPException(409, "같은 이름의 데이터베이스가 있어요")
        owner = next(u for u in app.db_users if u.role == "owner")
        owner_name, owner_host = owner.username, _host(app, owner)
        created = False
        try:
            if engine == "postgres":
                await pg_admin.create_owned_database(db, owner_name)
            else:
                await mysql_admin.create_owned_database(db, owner_name, owner_host)
            created = True
            database = Database(app_id=app.id, name=db)
            session.add(database)
            session.add(DbGrant(user=owner, database=database, role="owner"))
            audit.add(session, actor, "database.create", db, app=app_name, engine=engine, steps=op.summary())
            async with op.step("장부에 저장 (commit)"):
                await ledger.commit_verified(session, lambda c: _db_saved(db, c), f"database {db}")
        except Exception as e:
            unknown = isinstance(e, ledger.CommitUnknown)
            if created and not unknown:  # 저장 결과를 모르면 지우지 않는다 (services/ledger.py)
                try:
                    async with op.step(f"되돌리기: DB {db} 삭제"):
                        await (pg_admin.drop_database(db) if engine == "postgres" else mysql_admin.drop_database(db))
                except Exception:
                    pass
            await session.rollback()
            await audit.record(session, actor, "database.create", db, ok=False, error=str(e), app=app_name,
                               steps=op.summary(), **({"leftover": [f"{engine} database {db}"]} if unknown else {}))
            if unknown:
                raise HTTPException(503, f"장부 저장 결과를 확인하지 못했어요. DB {db} 은(는) 지우지 않았어요 "
                                         "— 목록에 보이면 정상이에요") from e
            if isinstance(e, ResourceExists):
                raise HTTPException(409, str(e)) from e
            raise HTTPException(500, "데이터베이스 생성 실패 (정리함, 원인은 감사 로그에 있어요)") from e
    # commit 결과 불명 → 확인 후 성공이면 database 는 rollback 으로 만료됐다 → 다시 읽는다
    saved = await session.scalar(select(Database).where(Database.name == db))
    return DatabaseOut(name=db, created_at=saved.created_at, bytes=None, primary=False)


async def _db_saved(db: str, s: AsyncSession) -> bool:
    return await s.scalar(select(Database.id).where(Database.name == db)) is not None


async def _user_saved(app_id: int, user: str, s: AsyncSession) -> bool:
    return await s.scalar(select(DbUser.id).where(DbUser.app_id == app_id, DbUser.username == user)) is not None


# ------------------------------------------------------------------ 계정

@router.post("/db-users", response_model=DbUserSecret, status_code=201)
async def add_user(
    name: str, body: DbUserCreate, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    async with locks.provisioning(session):
        app = await _app(session, name)
        app_id, app_name, engine = app.id, app.name, app.db_engine  # except 에서 ORM 속성을 건드리지 않게 (위 add_database 참고)
        try:
            user = naming.db_user_name(app_name, body.suffix)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(u.username == user for u in app.db_users):
            raise HTTPException(409, "이미 있는 계정이에요")
        wanted = _resolve(app, body.grants)
        host = _host(app) if engine == "mysql" else None
        pw = naming.new_password()
        env = _env(engine, app_name, user, pw, list(wanted))
        done: list[str] = []
        login = False
        try:
            async with op.step(f"계정 {user} 만들기"):
                if engine == "postgres":
                    await pg_admin.create_login(user, pw)
                else:
                    await mysql_admin.create_login(user, pw, host)
            login = True
            for db, role in wanted.items():
                async with op.step(f"{db} 권한 주기 ({role})"):
                    await _grant(engine, app_name, user, host, db, role)
                done.append(db)
            u = DbUser(app_id=app.id, username=user, host_pattern=host, role="user")
            dbs = {d.name: d for d in app.databases}
            u.grants = [DbGrant(database=dbs[db], role=role) for db, role in wanted.items()]
            session.add(u)
            audit.add(session, actor, "dbuser.create", user, app=app_name, grants=wanted, steps=op.summary())
            async with op.step("장부에 저장 (commit)"):
                await ledger.commit_verified(session, lambda c: _user_saved(app_id, user, c), f"db user {user}")
        except Exception as e:
            unknown = isinstance(e, ledger.CommitUnknown)
            if not unknown:  # 저장 결과를 모르면 지우지 않는다 (services/ledger.py)
                try:  # rollback(잠금 해제) 전에 정리
                    async with op.step(f"되돌리기: 계정 {user}"):
                        for db in reversed(done):
                            await _revoke(engine, app_name, user, host, db)
                        if login:
                            await (pg_admin.drop_login(user) if engine == "postgres"
                                   else mysql_admin.drop_login(user, host))
                except Exception:
                    pass
            await session.rollback()
            await audit.record(session, actor, "dbuser.create", user, ok=False, error=str(e), app=app_name,
                               steps=op.summary(), **({"leftover": [f"{engine} user {user}"]} if unknown else {}))
            if unknown:
                raise HTTPException(503, f"장부 저장 결과를 확인하지 못했어요. 계정 {user} 은(는) 지우지 않았어요 "
                                         "— 목록에 보이면 정상이에요 (비밀번호는 재발급하세요)") from e
            if isinstance(e, ResourceExists):
                raise HTTPException(409, str(e)) from e
            raise HTTPException(500, "계정 생성 실패 (정리함, 원인은 감사 로그에 있어요)") from e
    return DbUserSecret(username=user, env=env)


@router.put("/db-users/{username}/grants", status_code=204)
async def set_grants(
    name: str, username: str, body: GrantsUpdate, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """계정의 DB별 권한을 이 목록대로 맞춘다 (없는 DB 는 회수)."""
    op = progress.begin(request)
    # 프로비저닝 잠금 안에서: 장부 commit 결과가 불명일 때 원래 트랜잭션이 끝나기를 기다려 확인할 수 있게 (ledger)
    async with locks.provisioning(session):
        app = await _app(session, name)
        u = _user(app, username)
        if u.role == "owner":
            raise HTTPException(400, "소유자 계정의 권한은 바꿀 수 없어요")
        wanted = _resolve(app, body.grants)
        # commit 실패·audit.record 실패(rollback) 뒤엔 ORM 객체가 만료된다 → 쓸 값은 미리 꺼낸다
        app_id, app_name, engine, username, host = app.id, app.name, app.db_engine, u.username, u.host_pattern
        current = {g.database.name: g for g in u.grants}
        dbs = {d.name: d for d in app.databases}
        changes: dict[str, str] = {}
        try:
            for db, g in list(current.items()):
                if db not in wanted:
                    async with op.step(f"{db} 권한 회수 (만든 객체는 소유자에게)"):
                        await _revoke(engine, app_name, username, host, db)
                    u.grants.remove(g)
                    changes[db] = "회수"
            for db, role in wanted.items():
                if db in current and current[db].role == role:
                    continue
                async with op.step(f"{db} 권한 주기 ({role})"):
                    await _grant(engine, app_name, username, host, db, role)
                if db in current:
                    current[db].role = role
                else:
                    u.grants.append(DbGrant(database=dbs[db], role=role))
                changes[db] = role
            async with op.step("장부에 저장 (commit)"):
                await ledger.commit_verified(session, lambda c: _grants_saved(app_id, username, wanted, c),
                                             f"grants {username}")
        except Exception as e:
            await session.rollback()
            await audit.record(session, actor, "dbuser.grants", username, ok=False, error=str(e), applied=changes,
                               steps=op.summary())
            if isinstance(e, ledger.CommitUnknown):
                raise HTTPException(503, f"서버 권한은 바꿨지만 장부 저장 결과를 확인하지 못했어요 ({changes}). "
                                         "새로 고침해서 확인하세요") from e
            raise HTTPException(500, f"권한 변경 중 실패 (일부만 바뀌었을 수 있어요: {changes}). 원인은 감사 로그에 있어요") from e
    # 서버 권한은 이미 바뀌었다 → 감사 로그를 같은 트랜잭션에 넣으면 감사 실패 때 장부만 옛 권한으로 남는다.
    # 장부를 먼저 맞추고 기록은 record (실패해도 예외 없음, 위에서 꺼내 둔 값만 쓴다)
    await audit.record(session, actor, "dbuser.grants", username, app=app_name, changes=changes, steps=op.summary())


async def _grants_saved(app_id: int, user: str, wanted: dict[str, str], s: AsyncSession) -> bool:
    rows = await s.execute(select(Database.name, DbGrant.role).select_from(DbGrant)
                           .join(DbGrant.database).join(DbGrant.user)
                           .where(DbUser.app_id == app_id, DbUser.username == user))
    return dict(rows.all()) == wanted


@router.post("/db-users/{username}/reset-password", response_model=DbUserSecret)
async def reset_password(
    name: str, username: str, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    app = await _app(session, name)
    u = _user(app, username)
    pw = naming.new_password()
    # 응답(새 비밀번호)은 바꾸기 전에 만들어 둔다: 뒤의 audit.record 가 실패하면 rollback 으로 ORM 객체가 만료되어
    # lazy load 가 500 을 내고, 이미 바뀐 비밀번호를 영영 못 보게 된다
    app_name, engine, user, host = app.name, app.db_engine, u.username, _host(app, u)
    order = [d.name for d in app.databases]
    dbs = sorted((g.database.name for g in u.grants), key=order.index)
    out = DbUserSecret(username=user, env=_env(engine, app_name, user, pw, dbs))
    try:
        async with op.step(f"{user} 비밀번호 바꾸기"):
            if engine == "postgres":
                await pg_admin.set_password(user, pw)
            else:
                await mysql_admin.set_password(user, host, pw)
    except Exception as e:
        await audit.record(session, actor, "dbuser.reset_password", user, ok=False, error=str(e), steps=op.summary())
        raise HTTPException(500, "비밀번호 재발급 실패 (원인은 감사 로그에 있어요)") from e
    async with op.step("감사 로그 기록"):  # 실패해도 예외 없음 (새 비밀번호는 응답에 담는다)
        await audit.record(session, actor, "dbuser.reset_password", user, app=app_name, steps=op.summary())
    return out


@router.delete("/db-users/{username}", status_code=204)
async def delete_user(
    name: str, username: str, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    async with locks.provisioning(session):  # 장부 commit 결과 확인용 (set_grants 참고)
        app = await _app(session, name)
        u = _user(app, username)
        if u.role == "owner":
            raise HTTPException(400, "소유자 계정은 지울 수 없어요 (앱 삭제 시 함께 지워져요)")
        app_id, app_name, engine, host, raw_host = app.id, app.name, app.db_engine, _host(app, u), u.host_pattern
        db_names = [d.name for d in app.databases]
        try:
            # 권한이 없는 DB에도 객체가 남았을 수 있으니 앱의 모든 DB에서 정리
            for db in db_names:
                async with op.step(f"{db} 에서 객체 넘기고 권한 정리"):
                    if engine == "postgres":
                        await pg_admin.purge(db, naming.db_name(app_name), username)
                    else:
                        await _revoke(engine, app_name, username, raw_host, db)
            async with op.step(f"계정 {username} 지우기"):
                if engine == "postgres":
                    await pg_admin.drop_login(username)
                else:
                    await mysql_admin.drop_login(username, host)
            await session.delete(u)
            async with op.step("장부에 저장 (commit)"):
                await ledger.commit_verified(session, lambda c: _user_gone(app_id, username, c), f"delete {username}")
        except Exception as e:
            await session.rollback()
            await audit.record(session, actor, "dbuser.delete", username, ok=False, error=str(e), steps=op.summary())
            if isinstance(e, ledger.CommitUnknown):
                raise HTTPException(503, "서버에서는 계정을 지웠지만 장부 저장 결과를 확인하지 못했어요. 새로 고침해서 확인하세요") from e
            raise HTTPException(500, "계정 삭제 실패 (원인은 감사 로그에 있어요)") from e
    # 계정은 이미 서버에서 지워졌다 → 장부 commit 과 감사 기록을 분리 (set_grants 와 같은 이유)
    await audit.record(session, actor, "dbuser.delete", username, app=app_name, steps=op.summary())


async def _user_gone(app_id: int, user: str, s: AsyncSession) -> bool:
    return not await _user_saved(app_id, user, s)
