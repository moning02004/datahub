import os

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import AccessKey, App, DbUser
from ..schemas import AccessKeyOut, AppCreate, AppCreated, AppDetail, AppOut, AppUsage, Credentials, DbUserOut
from ..services import fs, mysql_admin, naming, pg_admin, s3_admin

router = APIRouter(prefix="/apps")


async def _usage(app: App, pg_sizes: dict, my_sizes: dict) -> AppUsage:
    db = naming.db_name(app.name)
    u = AppUsage()
    if app.db_engine == "postgres":
        u.db_bytes = pg_sizes.get(db)
    elif app.db_engine == "mysql":
        u.db_bytes = my_sizes.get(db)
    if app.bucket:
        try:
            u.bucket_bytes, u.bucket_objects = await run_in_threadpool(s3_admin.bucket_usage, app.bucket)
        except Exception:
            pass
    if app.volume_path:
        u.volume_bytes = await run_in_threadpool(fs.dir_size, app.volume_path)
    return u


async def _sizes() -> tuple[dict, dict]:
    pg, my = {}, {}
    try:
        pg = await pg_admin.database_sizes()
    except Exception:
        pass
    try:
        my = await mysql_admin.database_sizes()
    except Exception:
        pass
    return pg, my


@router.get("", response_model=list[AppOut])
async def list_apps(session: AsyncSession = Depends(get_session)):
    apps = (await session.scalars(select(App).order_by(App.name))).all()
    pg, my = await _sizes()
    out = []
    for a in apps:
        o = AppOut.model_validate(a, from_attributes=True)
        o.usage = await _usage(a, pg, my)
        out.append(o)
    return out


@router.get("/{name}", response_model=AppDetail)
async def get_app(name: str, session: AsyncSession = Depends(get_session)):
    app = await session.scalar(
        select(App).where(App.name == name).options(selectinload(App.db_users), selectinload(App.access_keys))
    )
    if not app:
        raise HTTPException(404, "app not found")
    pg, my = await _sizes()
    d = AppDetail.model_validate(app, from_attributes=True)
    d.usage = await _usage(app, pg, my)
    d.db_users = [DbUserOut.model_validate(u, from_attributes=True) for u in app.db_users]
    d.access_keys = [AccessKeyOut.model_validate(k, from_attributes=True) for k in app.access_keys]
    return d


@router.post("", response_model=AppCreated, status_code=201)
async def create_app(
    body: AppCreate, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    s = get_settings()
    name = naming.validate_name(body.name)
    if await session.scalar(select(App).where(App.name == name)):
        raise HTTPException(409, "app already exists")

    created: list[str] = []
    undo: list = []  # 실패 시 역순 실행할 정리 작업
    env: dict[str, str] = {}
    notes: list[str] = []
    app = App(name=name, db_engine=body.db_engine)

    try:
        if body.db_engine:
            db, user, pw = naming.db_name(name), naming.db_name(name), naming.new_password()
            if body.db_engine == "postgres":
                await pg_admin.create_app_db(db, user, pw)
                undo.append(lambda: pg_admin.drop_app_db(db, user))
                env["DATABASE_URL"] = f"postgres://{user}:{pw}@{s.public_host}:{s.pg_port}/{db}"
                app.db_users.append(DbUser(username=user, host_pattern=None, role="owner"))
            else:
                await mysql_admin.create_app_db(db, user, pw, s.app_host_pattern)
                undo.append(lambda: mysql_admin.drop_app_db(db, user, s.app_host_pattern))
                env |= {"DB_HOST": s.public_host, "DB_PORT": str(s.mysql_port), "DB_NAME": db,
                        "DB_USER": user, "DB_PASSWORD": pw}
                app.db_users.append(DbUser(username=user, host_pattern=s.app_host_pattern, role="owner"))
            created.append(f"{body.db_engine} database {db} + user {user}")

        if body.create_bucket:
            bucket = naming.bucket_name(name)
            await run_in_threadpool(s3_admin.create_bucket, bucket, body.bucket_versioning)
            undo.append(lambda: run_in_threadpool(s3_admin.delete_bucket, bucket))
            app.bucket = bucket
            env |= {"S3_ENDPOINT": f"http://{s.public_host}:9000", "S3_BUCKET": bucket, "S3_REGION": s.s3_region}
            created.append(f"bucket {bucket}")
            if body.bucket_public_read:
                notes.append("공개 읽기 정책은 아직 미구현 (TODO)")
            if body.issue_bucket_key:
                try:
                    key_id, secret = await run_in_threadpool(s3_admin.issue_bucket_key, bucket, f"{name}-app", "rw")
                    env |= {"S3_ACCESS_KEY_ID": key_id, "S3_SECRET_ACCESS_KEY": secret}
                    app.access_keys.append(AccessKey(access_key_id=key_id, name=f"{name}-app", permission="rw"))
                    created.append("bucket access key (rw)")
                except NotImplementedError as e:
                    notes.append(f"액세스 키 발급 건너뜀: {e}")

        if body.volume_quota_gb:
            notes.append("볼륨(NFS)은 호스트 에이전트 연동 전이라 건너뜀 (TODO)")

        session.add(app)
        await session.commit()
    except Exception as e:
        await session.rollback()
        for fn in reversed(undo):
            try:
                await fn()
            except Exception:
                pass
        await audit.record(session, actor, "app.create", name, ok=False, error=str(e), rolled_back=created)
        raise HTTPException(500, f"provisioning failed and was rolled back: {e}") from e

    await audit.record(session, actor, "app.create", name, created=created)
    return AppCreated(name=name, created=created, credentials=Credentials(env=env, notes=notes))
