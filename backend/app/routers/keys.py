"""앱 S3 액세스 키: 발급(rw/ro/wo, 앱 버킷 범위), 회수. 시크릿은 응답에 한 번만."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import AccessKey, App
from ..schemas import KeyCreate, KeyCreated
from ..services import s3_admin

router = APIRouter(prefix="/apps/{name}/keys")


@router.post("", response_model=KeyCreated, status_code=201)
async def issue_key(
    name: str, body: KeyCreate, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    app = await session.scalar(
        select(App).where(App.name == name).options(selectinload(App.buckets), selectinload(App.access_keys))
    )
    if not app:
        raise HTTPException(404, "app not found")
    owned = [b.name for b in app.buckets]
    buckets = body.buckets or owned
    if not buckets:
        raise HTTPException(400, "이 앱에는 버킷이 없어요")
    if not set(buckets) <= set(owned):
        raise HTTPException(400, "이 앱의 버킷만 지정할 수 있어요")
    key_name = f"{app.name}-{body.label}"
    if any(k.name == key_name for k in app.access_keys):
        raise HTTPException(409, "같은 이름의 키가 있어요")
    try:
        key_id, secret = await run_in_threadpool(s3_admin.issue_bucket_key, buckets, key_name, body.permission)
    except Exception as e:
        await audit.record(session, actor, "key.issue", key_name, ok=False, error=str(e), buckets=buckets)
        raise HTTPException(500, "키 발급 실패 (원인은 감사 로그에 있어요)") from e
    try:
        session.add(AccessKey(app_id=app.id, access_key_id=key_id, name=key_name, permission=body.permission))
        audit.add(session, actor, "key.issue", key_name, access_key_id=key_id, permission=body.permission,
                  buckets=buckets)
        await session.commit()
    except Exception as e:
        await session.rollback()
        try:
            await run_in_threadpool(s3_admin.revoke_key, key_id)
        except Exception:
            pass
        await audit.record(session, actor, "key.issue", key_name, ok=False, error=str(e))
        raise HTTPException(500, "키 저장 실패 (회수함, 원인은 감사 로그에 있어요)") from e
    s = get_settings()
    env = {"S3_ENDPOINT": s.s3_public_url, "S3_REGION": s.s3_region,
           "S3_ACCESS_KEY_ID": key_id, "S3_SECRET_ACCESS_KEY": secret}
    return KeyCreated(access_key_id=key_id, name=key_name, permission=body.permission, buckets=buckets, env=env)


@router.delete("/{access_key_id}", status_code=204)
async def revoke(
    name: str, access_key_id: str, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)
):
    k = await session.scalar(
        select(AccessKey).join(App).where(App.name == name, AccessKey.access_key_id == access_key_id)
    )
    if not k:
        raise HTTPException(404, "이 앱의 키가 아니에요")
    key_name = k.name  # commit 실패 뒤엔 ORM 속성 접근이 PendingRollbackError → try 전에 꺼낸다
    try:
        await run_in_threadpool(s3_admin.revoke_key, k.access_key_id)
        await session.delete(k)
        await session.commit()
    except Exception as e:
        await session.rollback()
        await audit.record(session, actor, "key.revoke", key_name, ok=False, error=str(e))
        raise HTTPException(500, "키 회수 실패 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "key.revoke", key_name, access_key_id=access_key_id)
