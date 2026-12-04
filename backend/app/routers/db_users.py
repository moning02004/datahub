"""앱의 데이터베이스와 계정.

- DB 추가: 엔진은 앱의 엔진 그대로 (섞지 않는다). 소유자 계정이 소유.
- 계정: 로그인 하나 + DB별 권한(readonly / full). 권한 변경은 DB 단위 GRANT/REVOKE.
- 비밀번호는 응답에 한 번만.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import App, Database, DbGrant, DbUser
from ..schemas import DatabaseCreate, DatabaseOut, DbUserCreate, DbUserSecret, GrantIn, GrantsUpdate
from ..services import locks, mysql_admin, naming, pg_admin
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


def _env(app: App, user: str, pw: str, dbs: list[str]) -> dict[str, str]:
    """접속 정보. 첫 DB 는 DATABASE_URL/DB_NAME, 나머지는 _<용도> 접미사."""
    s, base = get_settings(), naming.db_name(app.name)
    env: dict[str, str] = {}
    if app.db_engine == "mysql":
        env |= {"DB_HOST": s.public_host, "DB_PORT": str(s.mysql_port), "DB_USER": user, "DB_PASSWORD": pw}
    for i, db in enumerate(dbs):
        tag = "" if i == 0 else "_" + (db[len(base) + 1:] if db.startswith(base + "_") else db).upper()
        if app.db_engine == "postgres":
            env[f"DATABASE_URL{tag}"] = f"postgres://{user}:{pw}@{s.public_host}:{s.pg_port}/{db}"
        else:
            env[f"DB_NAME{tag}"] = db
    return env


async def _grant(app: App, user: str, host: str | None, db: str, role: str) -> None:
    owner = naming.db_name(app.name)
    if app.db_engine == "postgres":
        await pg_admin.grant(db, owner, user, role)
    else:
        await mysql_admin.grant(db, user, host or get_settings().app_host_pattern, role)


async def _revoke(app: App, user: str, host: str | None, db: str) -> None:
    owner = naming.db_name(app.name)
    if app.db_engine == "postgres":
        await pg_admin.revoke(db, owner, user)
    else:
        await mysql_admin.revoke(db, user, host or get_settings().app_host_pattern)


# ------------------------------------------------------------------ 데이터베이스

@router.post("/databases", response_model=DatabaseOut, status_code=201)
async def add_database(
    name: str, body: DatabaseCreate, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    async with locks.provisioning(session):
        app = await _app(session, name)
        db = naming.extra_db_name(app.name, body.suffix)
        if len(db) > 63:
            raise HTTPException(422, "DB 이름이 너무 길어요. 용도를 더 짧게 지어 주세요")
        if await session.scalar(select(Database).where(Database.name == db)):
            raise HTTPException(409, "같은 이름의 데이터베이스가 있어요")
        owner = next(u for u in app.db_users if u.role == "owner")
        created = False
        try:
            if app.db_engine == "postgres":
                await pg_admin.create_owned_database(db, owner.username)
            else:
                await mysql_admin.create_owned_database(db, owner.username, _host(app, owner))
            created = True
            database = Database(app_id=app.id, name=db)
            session.add(database)
            session.add(DbGrant(user=owner, database=database, role="owner"))
            audit.add(session, actor, "database.create", db, app=app.name, engine=app.db_engine)
            await session.commit()
        except Exception as e:
            app_name, engine = app.name, app.db_engine  # rollback 하면 ORM 객체가 만료되므로 먼저 꺼낸다
            if created:
                try:
                    await (pg_admin.drop_database(db) if engine == "postgres" else mysql_admin.drop_database(db))
                except Exception:
                    pass
            await session.rollback()
            await audit.record(session, actor, "database.create", db, ok=False, error=str(e), app=app_name)
            if isinstance(e, ResourceExists):
                raise HTTPException(409, str(e)) from e
            raise HTTPException(500, "데이터베이스 생성 실패 (정리함, 원인은 감사 로그에 있어요)") from e
    return DatabaseOut(name=db, created_at=database.created_at, bytes=None, primary=False)


# ------------------------------------------------------------------ 계정

@router.post("/db-users", response_model=DbUserSecret, status_code=201)
async def add_user(
    name: str, body: DbUserCreate, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    async with locks.provisioning(session):
        app = await _app(session, name)
        try:
            user = naming.db_user_name(app.name, body.suffix)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(u.username == user for u in app.db_users):
            raise HTTPException(409, "이미 있는 계정이에요")
        wanted = _resolve(app, body.grants)
        host = _host(app) if app.db_engine == "mysql" else None
        pw = naming.new_password()
        done: list[str] = []
        login = False
        try:
            if app.db_engine == "postgres":
                await pg_admin.create_login(user, pw)
            else:
                await mysql_admin.create_login(user, pw, host)
            login = True
            for db, role in wanted.items():
                await _grant(app, user, host, db, role)
                done.append(db)
            u = DbUser(app_id=app.id, username=user, host_pattern=host, role="user")
            dbs = {d.name: d for d in app.databases}
            u.grants = [DbGrant(database=dbs[db], role=role) for db, role in wanted.items()]
            session.add(u)
            audit.add(session, actor, "dbuser.create", user, app=app.name, grants=wanted)
            await session.commit()
        except Exception as e:
            app_name = app.name
            try:  # rollback 전에 정리 (rollback 하면 app 객체가 만료된다)
                for db in reversed(done):
                    await _revoke(app, user, host, db)
                if login:
                    await (pg_admin.drop_login(user) if app.db_engine == "postgres" else mysql_admin.drop_login(user, host))
            except Exception:
                pass
            await session.rollback()
            await audit.record(session, actor, "dbuser.create", user, ok=False, error=str(e), app=app_name)
            if isinstance(e, ResourceExists):
                raise HTTPException(409, str(e)) from e
            raise HTTPException(500, "계정 생성 실패 (정리함, 원인은 감사 로그에 있어요)") from e
    return DbUserSecret(username=user, env=_env(app, user, pw, list(wanted)))


@router.put("/db-users/{username}/grants", status_code=204)
async def set_grants(
    name: str, username: str, body: GrantsUpdate,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """계정의 DB별 권한을 이 목록대로 맞춘다 (없는 DB 는 회수)."""
    app = await _app(session, name)
    u = _user(app, username)
    if u.role == "owner":
        raise HTTPException(400, "소유자 계정의 권한은 바꿀 수 없어요")
    wanted = _resolve(app, body.grants)
    current = {g.database.name: g for g in u.grants}
    dbs = {d.name: d for d in app.databases}
    changes: dict[str, str] = {}
    try:
        for db, g in list(current.items()):
            if db not in wanted:
                await _revoke(app, u.username, u.host_pattern, db)
                u.grants.remove(g)
                changes[db] = "회수"
        for db, role in wanted.items():
            if db in current and current[db].role == role:
                continue
            await _grant(app, u.username, u.host_pattern, db, role)
            if db in current:
                current[db].role = role
            else:
                u.grants.append(DbGrant(database=dbs[db], role=role))
            changes[db] = role
        await session.commit()
    except Exception as e:
        username = u.username
        await session.rollback()
        await audit.record(session, actor, "dbuser.grants", username, ok=False, error=str(e), applied=changes)
        raise HTTPException(500, f"권한 변경 중 실패 (일부만 바뀌었을 수 있어요: {changes}). 원인은 감사 로그에 있어요") from e
    await audit.record(session, actor, "dbuser.grants", u.username, app=app.name, changes=changes)


@router.post("/db-users/{username}/reset-password", response_model=DbUserSecret)
async def reset_password(
    name: str, username: str, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    app = await _app(session, name)
    u = _user(app, username)
    pw = naming.new_password()
    try:
        if app.db_engine == "postgres":
            await pg_admin.set_password(u.username, pw)
        else:
            await mysql_admin.set_password(u.username, _host(app, u), pw)
    except Exception as e:
        await audit.record(session, actor, "dbuser.reset_password", u.username, ok=False, error=str(e))
        raise HTTPException(500, "비밀번호 재발급 실패 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "dbuser.reset_password", u.username, app=app.name)
    order = [d.name for d in app.databases]
    dbs = sorted((g.database.name for g in u.grants), key=order.index)
    return DbUserSecret(username=u.username, env=_env(app, u.username, pw, dbs))


@router.delete("/db-users/{username}", status_code=204)
async def delete_user(
    name: str, username: str, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    app = await _app(session, name)
    u = _user(app, username)
    if u.role == "owner":
        raise HTTPException(400, "소유자 계정은 지울 수 없어요 (앱 삭제 시 함께 지워져요)")
    try:
        # 권한이 없는 DB에도 객체가 남았을 수 있으니 앱의 모든 DB에서 정리
        for d in app.databases:
            if app.db_engine == "postgres":
                await pg_admin.purge(d.name, naming.db_name(app.name), u.username)
            else:
                await _revoke(app, u.username, u.host_pattern, d.name)
        if app.db_engine == "postgres":
            await pg_admin.drop_login(u.username)
        else:
            await mysql_admin.drop_login(u.username, _host(app, u))
        await session.delete(u)
        await session.commit()
    except Exception as e:
        await session.rollback()
        await audit.record(session, actor, "dbuser.delete", username, ok=False, error=str(e))
        raise HTTPException(500, "계정 삭제 실패 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "dbuser.delete", username, app=app.name)
