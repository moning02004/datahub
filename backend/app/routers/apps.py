import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import AccessKey, App, Bucket, Database, DbGrant, DbUser
from ..schemas import (
    AppDeleted,
    AccessKeyOut, AppCreate, AppCreated, AppDetail, AppOut, AppUsage, BucketOut, Credentials, DatabaseOut, DbEndpoint,
    DbGrantOut,
    DbUserOut,
)
from ..services import app_settings, fs, ledger, locks, mysql_admin, naming, pg_admin, progress, s3_admin
from ..services.errors import ResourceExists
from ..services.limits import gather_limited, measure

router = APIRouter(prefix="/apps")
log = logging.getLogger(__name__)


def _is_unique_violation(e: IntegrityError) -> bool:
    msg = str(e.orig).lower()
    return "unique" in msg or "duplicate key" in msg


def _failure_detail(msg: str, rolled_back: list[str], leftover: list[str]) -> str:
    """실패 응답: 무엇을 정리했고 무엇이 남았는지 정확히 (예전엔 남은 게 있어도 'rolled back' 이라고만 했다)."""
    parts = [msg]
    if rolled_back:
        parts.append("만들었던 것은 정리했어요: " + ", ".join(rolled_back))
    if leftover:
        parts.append("정리하지 못해 남아 있을 수 있어요 (직접 확인 필요): " + ", ".join(leftover))
    elif not rolled_back:
        parts.append("만든 리소스는 없어요")
    return ". ".join(parts)


async def bucket_out(b: Bucket, days: int, deadline: float | None = None) -> BucketOut:
    """사용량을 시간 안에 못 재면 bytes/objects = None (측정 불가)."""
    o = BucketOut.model_validate(b, from_attributes=True)
    if b.access == "public":
        o.public_url = s3_admin.public_url(b.name)
    if b.versioning:
        o.version_days = days
    usage = await measure(run_in_threadpool(s3_admin.bucket_usage, b.name, deadline), f"bucket {b.name}",
                          deadline=deadline)
    if usage is not None:
        o.bytes, o.objects = usage
    return o


async def buckets_out(buckets: list[Bucket], days: int) -> list[BucketOut]:
    deadline = time.monotonic() + get_settings().external_timeout
    return await gather_limited(bucket_out(b, days, deadline) for b in buckets)


def _db_sizes(app: App, pg_sizes: dict | None, my_sizes: dict | None) -> dict[str, int | None]:
    sizes = (pg_sizes if app.db_engine == "postgres" else my_sizes) or {}
    return {d.name: sizes.get(d.name) for d in app.databases}


async def _usage(app: App, pg_sizes: dict | None, my_sizes: dict | None, buckets: list[BucketOut]) -> AppUsage:
    u = AppUsage()
    # 하나라도 측정하지 못하면 합계도 None (일부만 더한 값은 실제보다 작아 보여 오해를 부른다)
    sizes = list(_db_sizes(app, pg_sizes, my_sizes).values())
    if sizes and None not in sizes:
        u.db_bytes = sum(sizes)
    if buckets and all(b.bytes is not None for b in buckets):
        u.bucket_bytes = sum(b.bytes for b in buckets)
        u.bucket_objects = sum(b.objects or 0 for b in buckets)
    if app.volume_path:
        u.volume_bytes = await measure(run_in_threadpool(fs.dir_size, app.volume_path), f"volume {app.volume_path}")
    return u


async def _sizes(engines: set[str | None]) -> tuple[dict | None, dict | None]:
    """쓰는 엔진만 병렬 조회 (Postgres 앱만 보는데 멈춘 MySQL 을 기다리지 않게). 실패·시간 초과 = None."""
    async def none():
        return None

    return tuple(await asyncio.gather(
        measure(pg_admin.database_sizes(), "pg sizes") if "postgres" in engines else none(),
        measure(mysql_admin.database_sizes(), "mysql sizes") if "mysql" in engines else none(),
    ))


@router.get("", response_model=list[AppOut])
async def list_apps(session: AsyncSession = Depends(get_session)):
    apps = (await session.scalars(
        select(App).order_by(App.name).options(selectinload(App.buckets), selectinload(App.databases))
    )).all()
    days = await app_settings.version_days(session)
    (pg, my), all_buckets = await asyncio.gather(
        _sizes({a.db_engine for a in apps}), buckets_out([b for a in apps for b in a.buckets], days)
    )
    by_name = {b.name: b for b in all_buckets}
    out = []
    for a in apps:
        buckets = [by_name[b.name] for b in a.buckets]
        o = AppOut(name=a.name, db_engine=a.db_engine, buckets=buckets, volume_path=a.volume_path,
                   volume_quota_gb=a.volume_quota_gb, created_at=a.created_at)
        o.usage = await _usage(a, pg, my, buckets)
        out.append(o)
    return out


@router.get("/{name}", response_model=AppDetail)
async def get_app(name: str, session: AsyncSession = Depends(get_session)):
    app = await session.scalar(
        select(App).where(App.name == name).options(
            selectinload(App.db_users).selectinload(DbUser.grants).selectinload(DbGrant.database),
            selectinload(App.access_keys), selectinload(App.buckets), selectinload(App.databases),
        )
    )
    if not app:
        raise HTTPException(404, "app not found")
    days = await app_settings.version_days(session)
    (pg, my), buckets = await asyncio.gather(_sizes({app.db_engine}), buckets_out(app.buckets, days))
    d = AppDetail(name=app.name, db_engine=app.db_engine, buckets=buckets, volume_path=app.volume_path,
                  volume_quota_gb=app.volume_quota_gb, created_at=app.created_at)
    d.usage = await _usage(app, pg, my, buckets)
    if app.db_engine:
        s = get_settings()
        d.db_endpoint = DbEndpoint(host=s.db_public_host, port=s.db_public_pg_port if app.db_engine == "postgres" else s.db_public_mysql_port)
    sizes = _db_sizes(app, pg, my)
    primary = naming.db_name(app.name) if app.db_engine else None
    d.databases = [DatabaseOut(name=x.name, created_at=x.created_at, bytes=sizes.get(x.name), primary=x.name == primary)
                   for x in app.databases]
    order = {x.name: i for i, x in enumerate(app.databases)}
    d.db_users = [
        DbUserOut(username=u.username, host_pattern=u.host_pattern, role=u.role, created_at=u.created_at,
                  grants=sorted((DbGrantOut(database=g.database.name, role=g.role) for g in u.grants),
                                key=lambda g: order.get(g.database, 0)))
        for u in app.db_users
    ]
    d.access_keys = [AccessKeyOut.model_validate(k, from_attributes=True) for k in app.access_keys]
    return d


@router.post("", response_model=AppCreated, status_code=201)
async def create_app(
    body: AppCreate, request: Request, session: AsyncSession = Depends(get_session),
    actor: str = Depends(current_actor),
):
    op = progress.begin(request)  # 화면이 X-Console-Op 로 진행 단계를 폴링한다
    try:  # 형식은 스키마가 이미 검사. 여기선 예약어(console, postgres, xn-- …)·S3 금지 버킷 이름
        name = naming.check_new_app_name(body.name)
        for b in body.buckets:
            naming.bucket_name(name, b.suffix)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    suffixes = [b.suffix for b in body.buckets]
    if len(set(suffixes)) != len(suffixes):
        raise HTTPException(422, "버킷 이름이 겹쳐요")
    # 같은 이름 동시 등록 방지: 장부 확인 → 생성 → commit 을 한 줄로 (진 요청이 이긴 요청의 리소스를 지우지 않게)
    async with locks.provisioning(session):
        return await _create_app(session, actor, name, body, op)


def _db_env(engine: str, user: str, pw: str, db: str) -> dict[str, str]:
    """앱 소유자 계정의 접속 정보 (등록 직후·다시 만들기 같은 형식)"""
    s = get_settings()
    if engine == "postgres":
        return {"DATABASE_URL": f"postgres://{user}:{pw}@{s.db_public_host}:{s.db_public_pg_port}/{db}"}
    return {"DB_HOST": s.db_public_host, "DB_PORT": str(s.db_public_mysql_port), "DB_NAME": db,
            "DB_USER": user, "DB_PASSWORD": pw}


def _bucket_env(app_name: str, buckets: list[Bucket]) -> dict[str, str]:
    """버킷 접속 정보 (키 제외). 같은 종류의 첫 버킷은 짧은 이름, 나머지는 S3_BUCKET_<용도>"""
    s = get_settings()
    env: dict[str, str] = {}
    first = {"private": True, "public": True}
    for b in buckets:
        if b.access == "private" and first["private"]:
            env["S3_BUCKET"], first["private"] = b.name, False
        elif b.access == "public" and first["public"]:
            env["S3_PUBLIC_BUCKET"], first["public"] = b.name, False
            env["S3_PUBLIC_URL"] = s3_admin.public_url(b.name)
        else:
            suffix = b.name[len(app_name) + 1:] if b.name.startswith(f"{app_name}-") else b.name
            env[f"S3_BUCKET_{suffix.upper().replace('-', '_')}"] = b.name
    return env | {"S3_ENDPOINT": s.s3_public_url, "S3_REGION": s.s3_region}


async def _app_saved(name: str, s: AsyncSession) -> bool:
    return await s.scalar(select(App.id).where(App.name == name)) is not None


async def _create_app(session: AsyncSession, actor: str, name: str, body: AppCreate, op: progress.Op) -> AppCreated:
    s = get_settings()
    days = await app_settings.version_days(session)  # 버저닝 버킷의 이전 버전 보관 일수 (설정 화면)
    async with op.step("같은 이름이 있는지 확인"):
        if await session.scalar(select(App).where(App.name == name)):
            raise HTTPException(409, "app already exists")
        if body.db_engine and await session.scalar(select(Database).where(Database.name == naming.db_name(name))):
            raise HTTPException(409, f"같은 이름의 데이터베이스({naming.db_name(name)})가 이미 있어요")

    created: list[str] = []
    undo: list[tuple[str, object]] = []  # 실패 시 역순 실행할 (리소스 이름, 정리 작업)
    env: dict[str, str] = {}
    notes: list[str] = []
    app = App(name=name, db_engine=body.db_engine)

    try:
        if body.db_engine:
            db, user, pw = naming.db_name(name), naming.db_name(name), naming.new_password()
            if body.db_engine == "postgres":
                async with op.step(f"데이터베이스 {db} 만들기"):
                    await pg_admin.create_app_db(db, user, pw)
                undo.append((f"postgres database {db} + role {user}", lambda: pg_admin.drop_app_db(db, user)))
                env |= _db_env("postgres", user, pw, db)
                owner = DbUser(username=user, host_pattern=None, role="owner")
            else:
                async with op.step(f"데이터베이스 {db} 만들기"):
                    await mysql_admin.create_app_db(db, user, pw, s.app_host_pattern)
                undo.append((f"mysql database {db} + user {user}",
                             lambda: mysql_admin.drop_app_db(db, user, s.app_host_pattern)))
                env |= _db_env("mysql", user, pw, db)
                owner = DbUser(username=user, host_pattern=s.app_host_pattern, role="owner")
            database = Database(name=db)
            app.databases.append(database)
            app.db_users.append(owner)
            owner.grants.append(DbGrant(database=database, role="owner"))
            created.append(f"{body.db_engine} database {db} + user {user}")

        for spec in body.buckets:
            bucket = naming.bucket_name(name, spec.suffix)
            async with op.step(f"버킷 {bucket} 만들기"):
                await run_in_threadpool(s3_admin.create_bucket, bucket, spec.versioning, days)
            undo.append((f"bucket {bucket}", lambda bucket=bucket: run_in_threadpool(s3_admin.delete_bucket, bucket)))
            if spec.access == "public":
                async with op.step(f"버킷 {bucket} 공개 읽기 정책 걸기"):
                    await run_in_threadpool(s3_admin.set_public_read, bucket, True)
            app.buckets.append(Bucket(name=bucket, access=spec.access, versioning=spec.versioning))
            created.append(f"bucket {bucket} ({'공개 읽기' if spec.access == 'public' else '비공개'})")
        if body.buckets:
            env |= _bucket_env(name, app.buckets)
            if body.issue_bucket_key:
                buckets = [b.name for b in app.buckets]
                async with op.step("앱 전용 액세스 키 발급"):
                    key_id, secret = await run_in_threadpool(s3_admin.issue_bucket_key, buckets, f"{name}-app", "rw")
                undo.append((f"access key {key_id}",
                             lambda key_id=key_id: run_in_threadpool(s3_admin.revoke_key, key_id)))
                env |= {"S3_ACCESS_KEY_ID": key_id, "S3_SECRET_ACCESS_KEY": secret}
                app.access_keys.append(AccessKey(access_key_id=key_id, name=f"{name}-app", permission="rw"))
                created.append(f"access key {key_id} (rw)")

        if body.volume_quota_gb:
            notes.append("볼륨(NFS)은 호스트 에이전트 연동 전이라 건너뜀 (TODO)")

        session.add(app)
        # 감사 로그를 앱 행과 같은 트랜잭션으로: commit 이 성공하면 둘 다, 실패하면 둘 다 없음(→ undo)
        audit.add(session, actor, "app.create", name, created=created, steps=op.summary())
        async with op.step("장부에 저장 (commit)"):
            # 결과를 모르는 실패(시간 초과·연결 끊김)면 실제로 저장됐는지 다시 확인 → 저장됐으면 성공 (services/ledger.py)
            await ledger.commit_verified(session, lambda c: _app_saved(name, c), f"app {name}")
    except Exception as e:
        # 외부 리소스 정리는 rollback 전에 (rollback 하면 프로비저닝 잠금(advisory xact lock)이 풀린다)
        rolled_back, leftover = [], list(getattr(e, "leftover", []))  # 서비스 함수가 스스로 못 지운 것
        if isinstance(e, ledger.CommitUnknown):
            # 장부에 저장됐을 수도 있다 → 지우면 "장부엔 있는데 리소스는 없는" 앱이 된다. 남겨 두고 알린다
            leftover += [label for label, _ in undo]
        else:
            for label, fn in reversed(undo):
                try:
                    async with op.step(f"되돌리기: {label}"):
                        await fn()
                    rolled_back.append(label)
                except Exception:  # noqa: BLE001
                    log.exception("app.create undo failed: %s", label)
                    leftover.append(label)
        await session.rollback()
        await audit.record(session, actor, "app.create", name, ok=False, error=str(e),
                           rolled_back=rolled_back, leftover=leftover, steps=op.summary())
        if isinstance(e, ledger.CommitUnknown):
            status, msg = 503, "장부 저장 결과를 확인하지 못했어요. 만든 리소스는 지우지 않았어요 — 앱 목록에 보이면 정상이에요"
        elif isinstance(e, ResourceExists):
            status, msg = 409, str(e)
        elif isinstance(e, IntegrityError) and _is_unique_violation(e):  # 다른 경로(DB·버킷 추가)와 이름이 겹침
            status, msg = 409, "같은 이름의 리소스가 이미 장부에 있어요"
        else:
            status, msg = 500, "앱 등록 실패 (원인은 감사 로그에 있어요)"  # 내부 예외 원문은 응답에 넣지 않는다
        raise HTTPException(status, _failure_detail(msg, rolled_back, leftover)) from e

    return AppCreated(name=name, created=created, credentials=Credentials(env=env, notes=notes))


@router.post("/{name}/credentials", response_model=Credentials)
async def regenerate_credentials(
    name: str, request: Request, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """등록 직후의 접속 정보를 다시 만든다 (최고관리자만, deps.enforce_role).
    소유자 계정 비밀번호를 바꾸고 앱 전용 키(<앱>-app)를 새로 발급한 뒤 이전 키를 회수한다 → 이전 값으로는 접속할 수 없다.
    순서: 새 키 발급 → 비밀번호 변경 (여기까지 실패하면 새 키를 회수하고 아무것도 안 바뀜) → 이전 키 회수 → 장부.
    비밀번호가 바뀐 뒤의 실패(이전 키 회수·장부)는 새 접속 정보를 잃지 않게 응답에 담고 notes 로 알린다."""
    op = progress.begin(request)
    async with locks.provisioning(session):
        app = await session.scalar(
            select(App).where(App.name == name).options(
                selectinload(App.db_users), selectinload(App.access_keys),
                selectinload(App.buckets), selectinload(App.databases))
        )
        if not app:
            raise HTTPException(404, "app not found")
        # commit·rollback 뒤엔 ORM 속성을 못 읽는다 → 쓸 값은 먼저 꺼내 둔다
        app_name, app_id, engine = app.name, app.id, app.db_engine
        owner = next((u for u in app.db_users if u.role == "owner"), None)
        owner_user, owner_host = (owner.username, owner.host_pattern) if owner else (None, None)
        dbs = [d.name for d in app.databases]
        primary = naming.db_name(app_name) if engine else None
        db = primary if primary in dbs else (dbs[0] if dbs else None)
        buckets = [b.name for b in app.buckets]
        bucket_env = _bucket_env(app_name, app.buckets) if buckets else {}
        key_name = f"{app_name}-app"
        old_keys = {k.access_key_id: k for k in app.access_keys if k.name == key_name}
        with_db = bool(engine and owner_user and db)
        if not with_db and not buckets:
            raise HTTPException(400, "다시 만들 접속 정보가 없어요 (데이터베이스·버킷이 없어요)")

        env: dict[str, str] = {}
        notes: list[str] = []
        new_key: str | None = None
        try:
            if buckets:
                async with op.step("새 앱 전용 액세스 키 발급"):
                    new_key, secret = await run_in_threadpool(s3_admin.issue_bucket_key, buckets, key_name, "rw")
            if with_db:
                pw = naming.new_password()
                async with op.step(f"{owner_user} 비밀번호 바꾸기"):
                    if engine == "postgres":
                        await pg_admin.set_password(owner_user, pw)
                    else:
                        await mysql_admin.set_password(owner_user, owner_host, pw)
                env |= _db_env(engine, owner_user, pw, db)
        except Exception as e:
            if new_key:
                try:
                    async with op.step(f"되돌리기: 새 키 {new_key} 회수"):
                        await run_in_threadpool(s3_admin.revoke_key, new_key, True)
                except Exception:  # noqa: BLE001
                    log.exception("credentials undo failed: %s", new_key)
            await session.rollback()
            await audit.record(session, actor, "app.credentials", app_name, ok=False, error=str(e), steps=op.summary())
            raise HTTPException(500, "접속 정보를 다시 만들지 못했어요. 이전 값은 그대로예요 (원인은 감사 로그에 있어요)") from e
        if new_key:
            env |= bucket_env | {"S3_ACCESS_KEY_ID": new_key, "S3_SECRET_ACCESS_KEY": secret}

        revoked: list[str] = []
        failed: list[str] = []
        for kid in old_keys:
            try:
                async with op.step(f"이전 키 {kid} 회수"):
                    await run_in_threadpool(s3_admin.revoke_key, kid, True)
                revoked.append(kid)
            except Exception:  # noqa: BLE001
                log.exception("credentials: old key revoke failed: %s", kid)
                failed.append(kid)
        if failed:
            notes.append(f"이전 키 {', '.join(failed)} 을(를) 회수하지 못해 아직 쓸 수 있어요. 액세스 키 탭에서 회수하세요")

        detail = {"user": owner_user if with_db else None, "new_key": new_key, "revoked": revoked, "failed": failed}
        try:
            for kid in revoked:
                await session.delete(old_keys[kid])
            if new_key:
                session.add(AccessKey(app_id=app_id, access_key_id=new_key, name=key_name, permission="rw"))
            audit.add(session, actor, "app.credentials", app_name, **detail, steps=op.summary())
            async with op.step("장부에 저장 (commit)"):
                saved = (lambda c: _key_saved(new_key, c)) if new_key else (lambda c: _true())
                await ledger.commit_verified(session, saved, f"credentials {app_name}")
        except Exception as e:  # 바뀐 비밀번호·새 키는 되돌릴 수 없다 → 응답은 그대로 주고 알린다
            log.exception("credentials ledger failed: %s", app_name)
            await session.rollback()
            await audit.record(session, actor, "app.credentials", app_name, ok=False, error=str(e),
                               ledger_failed=True, **detail, steps=op.summary())
            notes.append("접속 정보는 바뀌었지만 장부 저장에 실패해 액세스 키 목록이 실제와 다를 수 있어요")
    return Credentials(env=env, notes=notes)


async def _key_saved(key_id: str, s: AsyncSession) -> bool:
    return await s.scalar(select(AccessKey.id).where(AccessKey.access_key_id == key_id)) is not None


async def _true() -> bool:
    return True


@router.delete("/{name}", response_model=AppDeleted)
async def delete_app(
    name: str, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """앱 삭제: 키 회수 → 버킷 비우고 삭제(이전 버전 포함) → DB 삭제 → DB 계정 삭제 → 장부 정리. 되돌릴 수 없다.

    하나가 실패해도 나머지는 계속한다 (지울 수 있는 건 지운다). 지운 리소스만 장부에서 빼고, 하나라도 남으면 앱은 남긴다
    → 다시 삭제하면 남은 것만 다시 시도한다 (각 삭제는 이미 없으면 성공).
    키를 먼저 회수해 비우는 동안 앱이 새 파일을 올리지 못하게 한다.
    """
    op = progress.begin(request)
    async with locks.provisioning(session):
        app = await session.scalar(
            select(App).where(App.name == name).options(
                selectinload(App.db_users).selectinload(DbUser.grants), selectinload(App.access_keys),
                selectinload(App.buckets), selectinload(App.databases).selectinload(Database.grants),
            )
        )
        if not app:
            raise HTTPException(404, "app not found")
        engine, app_id = app.db_engine, app.id
        host_default = get_settings().app_host_pattern

        def drop_db(db: str):
            return pg_admin.drop_database(db) if engine == "postgres" else mysql_admin.drop_database(db)

        def drop_user(u: DbUser):
            return (pg_admin.drop_login(u.username) if engine == "postgres"
                    else mysql_admin.drop_login(u.username, u.host_pattern or host_default))

        # (화면·감사 로그 이름, 단계 이름, 실행, 장부 행)
        plan = []
        for k in app.access_keys:
            kid = k.access_key_id
            plan.append((f"액세스 키 {kid}", f"키 {kid} 회수", lambda kid=kid: run_in_threadpool(s3_admin.revoke_key, kid, True), k))
        for b in app.buckets:
            plan.append((f"버킷 {b.name}", f"버킷 {b.name} 비우고 삭제" + (" (이전 버전 포함)" if b.versioning else ""),
                         lambda n=b.name: run_in_threadpool(s3_admin.empty_and_delete_bucket, n), b))
        for d in app.databases:
            plan.append((f"데이터베이스 {d.name}", f"데이터베이스 {d.name} 삭제", lambda n=d.name: drop_db(n), d))
        for u in sorted(app.db_users, key=lambda u: u.role == "owner"):  # 소유자 계정은 마지막
            plan.append((f"DB 계정 {u.username}", f"DB 계정 {u.username} 삭제", lambda u=u: drop_user(u), u))

        deleted, failed, errors, gone = [], [], {}, []
        for label, step, run, row in plan:
            try:
                async with op.step(step):
                    await run()
            except Exception as e:  # noqa: BLE001 — 나머지는 계속
                log.warning("app delete %s: %s 실패: %r", name, label, e)
                failed.append(label)
                errors[label] = str(e)[:300]
                continue
            deleted.append(label)
            gone.append((type(row), row.id))
            await session.delete(row)
        if not failed:
            await session.delete(app)
            gone.append((App, app_id))
        audit.add(session, actor, "app.delete", name, ok=not failed, app_deleted=not failed, deleted=deleted,
                  failed=failed, steps=op.summary(), **({"errors": errors} if errors else {}))
        try:
            async with op.step("장부에서 지우기 (commit)"):
                await ledger.commit_verified(session, lambda c: _rows_gone(gone, c), f"delete app {name}")
        except Exception as e:
            await session.rollback()
            await audit.record(session, actor, "app.delete", name, ok=False, deleted=deleted, failed=failed,
                               error=str(e), steps=op.summary())
            if isinstance(e, ledger.CommitUnknown):
                raise HTTPException(503, "리소스는 지웠지만 장부 정리 결과를 확인하지 못했어요. "
                                         "새로 고침해서 앱이 남아 있으면 다시 삭제하세요") from e
            raise HTTPException(500, "리소스는 지웠지만 장부를 정리하지 못했어요. 다시 삭제하면 남은 것을 정리해요 "
                                     "(원인은 감사 로그에 있어요)") from e
    return AppDeleted(name=name, app_deleted=not failed, deleted=deleted, failed=failed)


async def _rows_gone(gone: list[tuple[type, int]], s: AsyncSession) -> bool:
    for model, row_id in gone:
        if await s.scalar(select(model.id).where(model.id == row_id)):
            return False
    return True
