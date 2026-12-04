"""앱 S3 액세스 키: 발급(rw/ro/wo, 앱 버킷 범위), 회수. 시크릿은 응답에 한 번만."""

from fastapi import APIRouter, Depends, HTTPException, Request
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
from ..services import ledger, locks, progress, s3_admin

router = APIRouter(prefix="/apps/{name}/keys")


@router.post("", response_model=KeyCreated, status_code=201)
async def issue_key(
    name: str, body: KeyCreate, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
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
    app_id = app.id
    try:
        async with op.step("RustFS 에 키 발급 (버킷 정책 포함)"):
            key_id, secret = await run_in_threadpool(s3_admin.issue_bucket_key, buckets, key_name, body.permission)
    except Exception as e:
        await audit.record(session, actor, "key.issue", key_name, ok=False, error=str(e), buckets=buckets,
                           steps=op.summary())
        raise HTTPException(500, "키 발급 실패 (원인은 감사 로그에 있어요)") from e
    try:
        session.add(AccessKey(app_id=app_id, access_key_id=key_id, name=key_name, permission=body.permission))
        audit.add(session, actor, "key.issue", key_name, access_key_id=key_id, permission=body.permission,
                  buckets=buckets, steps=op.summary())
        async with op.step("장부에 저장 (commit)"):
            await ledger.commit_verified(session, lambda c: _key_saved(key_id, c), f"key {key_id}")
    except Exception as e:
        unknown = isinstance(e, ledger.CommitUnknown)
        await session.rollback()
        if not unknown:  # 저장 결과를 모르면 회수하지 않는다 (services/ledger.py)
            try:
                async with op.step(f"되돌리기: 키 {key_id} 회수"):
                    await run_in_threadpool(s3_admin.revoke_key, key_id)
            except Exception:
                pass
        await audit.record(session, actor, "key.issue", key_name, ok=False, error=str(e), steps=op.summary(),
                           **({"leftover": [f"access key {key_id}"]} if unknown else {}))
        if unknown:
            raise HTTPException(503, f"장부 저장 결과를 확인하지 못했어요. 키 {key_id} 은(는) 회수하지 않았어요 "
                                     "— 목록에 보이면 정상이에요 (시크릿은 다시 볼 수 없으니 새로 발급하세요)") from e
        raise HTTPException(500, "키 저장 실패 (회수함, 원인은 감사 로그에 있어요)") from e
    s = get_settings()
    env = {"S3_ENDPOINT": s.s3_public_url, "S3_REGION": s.s3_region,
           "S3_ACCESS_KEY_ID": key_id, "S3_SECRET_ACCESS_KEY": secret}
    return KeyCreated(access_key_id=key_id, name=key_name, permission=body.permission, buckets=buckets, env=env)


async def _key_saved(key_id: str, s: AsyncSession) -> bool:
    return await s.scalar(select(AccessKey.id).where(AccessKey.access_key_id == key_id)) is not None


@router.delete("/{access_key_id}", status_code=204)
async def revoke(
    name: str, access_key_id: str, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    async with locks.provisioning(session):  # 장부 commit 결과가 불명일 때 원래 트랜잭션을 기다려 확인 (ledger)
        k = await session.scalar(
            select(AccessKey).join(App).where(App.name == name, AccessKey.access_key_id == access_key_id)
        )
        if not k:
            raise HTTPException(404, "이 앱의 키가 아니에요")
        key_name = k.name  # commit 실패 뒤엔 ORM 속성 접근이 PendingRollbackError → try 전에 꺼낸다
        try:
            async with op.step(f"RustFS 에서 키 {access_key_id} 회수"):
                await run_in_threadpool(s3_admin.revoke_key, access_key_id)
            await session.delete(k)
            async with op.step("장부에 저장 (commit)"):
                await ledger.commit_verified(session, lambda c: _key_gone(access_key_id, c), f"revoke {access_key_id}")
        except Exception as e:
            await session.rollback()
            await audit.record(session, actor, "key.revoke", key_name, ok=False, error=str(e), steps=op.summary())
            if isinstance(e, ledger.CommitUnknown):
                raise HTTPException(503, "RustFS 에서는 키를 회수했지만 장부 저장 결과를 확인하지 못했어요. 새로 고침해서 확인하세요") from e
            raise HTTPException(500, "키 회수 실패 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "key.revoke", key_name, access_key_id=access_key_id, steps=op.summary())


async def _key_gone(key_id: str, s: AsyncSession) -> bool:
    return not await _key_saved(key_id, s)
