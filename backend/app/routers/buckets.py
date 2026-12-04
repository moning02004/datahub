"""앱 버킷 관리: 추가, 파일 탐색·업로드·삭제, 임시 공개 링크(서명 URL).

공개 범위(비공개/공개 읽기)는 버킷을 만들 때만 정한다. 나중에 바꾸면 비공개 파일이 실수로
공개되거나, 공개 주소를 쓰던 곳이 한꺼번에 깨지므로 바꾸는 API 를 두지 않는다.

- 공개(public): 익명 GetObject 허용 버킷 정책. 객체 URL 을 아는 누구나 읽을 수 있다 (목록 조회는 불가).
- 비공개(private): 정책 없음. 필요할 때 서명 URL 로 특정 객체만 잠깐(최대 7일) 공개한다.
  서명 URL 은 만료 전에는 회수할 수 없다 → 짧게 쓰고, 발급은 감사 로그에 남긴다.
"""

import os
import tempfile

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import App, Bucket
from ..schemas import BrowseOut, BucketCreate, BucketOut, ObjectOut, PresignOut, PresignRequest
from ..services import ledger, locks, naming, progress, s3_admin
from ..services.errors import ResourceExists
from .apps import bucket_out

router = APIRouter(prefix="/apps/{name}/buckets")


async def _app(session: AsyncSession, name: str) -> App:
    app = await session.scalar(select(App).where(App.name == name))
    if not app:
        raise HTTPException(404, "app not found")
    return app


async def _bucket(session: AsyncSession, name: str, bucket: str) -> Bucket:
    app = await _app(session, name)
    b = await session.scalar(select(Bucket).where(Bucket.app_id == app.id, Bucket.name == bucket))
    if not b:
        raise HTTPException(404, "이 앱의 버킷이 아니에요")
    return b


@router.post("", response_model=BucketOut, status_code=201)
async def add_bucket(
    name: str, body: BucketCreate, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    async with locks.provisioning(session):
        app = await _app(session, name)
        # commit 이 실패하면 세션이 rollback 대기 상태가 되어 ORM 속성 접근이 PendingRollbackError 를 낸다
        # → except 에서 쓸 값은 try 전에 꺼내 둔다
        app_id, app_name = app.id, app.name
        bucket = naming.bucket_name(app_name, body.suffix)
        if await session.scalar(select(Bucket).where(Bucket.name == bucket)):
            raise HTTPException(409, "이미 있는 버킷이에요")
        created = False
        try:
            async with op.step(f"버킷 {bucket} 만들기"):
                await run_in_threadpool(s3_admin.create_bucket, bucket, body.versioning)
            created = True
            if body.access == "public":
                async with op.step("공개 읽기 정책 걸기"):
                    await run_in_threadpool(s3_admin.set_public_read, bucket, True)
            b = Bucket(app_id=app_id, name=bucket, access=body.access, versioning=body.versioning)
            session.add(b)
            audit.add(session, actor, "bucket.create", bucket, app=app_name, access=body.access, steps=op.summary())
            async with op.step("장부에 저장 (commit)"):
                await ledger.commit_verified(session, lambda c: _bucket_saved(bucket, c), f"bucket {bucket}")
        except Exception as e:
            unknown = isinstance(e, ledger.CommitUnknown)
            if created and not unknown:  # rollback(잠금 해제) 전에 정리. 저장 결과를 모르면 지우지 않는다
                try:
                    async with op.step(f"되돌리기: 버킷 {bucket} 삭제"):
                        await run_in_threadpool(s3_admin.delete_bucket, bucket)
                except Exception:
                    pass
            await session.rollback()
            await audit.record(session, actor, "bucket.create", bucket, ok=False, error=str(e), app=app_name,
                               steps=op.summary(), **({"leftover": [f"bucket {bucket}"]} if unknown else {}))
            if unknown:
                raise HTTPException(503, f"장부 저장 결과를 확인하지 못했어요. 버킷 {bucket} 은(는) 지우지 않았어요 "
                                         "— 목록에 보이면 정상이에요") from e
            if isinstance(e, ResourceExists):
                raise HTTPException(409, str(e)) from e
            raise HTTPException(500, "버킷 생성 실패 (정리함, 원인은 감사 로그에 있어요)") from e
    # commit 이 결과 불명 → 확인 후 성공이면 b 는 rollback 으로 만료됐다 → 다시 읽는다
    b = await session.scalar(select(Bucket).where(Bucket.name == bucket))
    return await bucket_out(b)


async def _bucket_saved(bucket: str, s: AsyncSession) -> bool:
    return await s.scalar(select(Bucket.id).where(Bucket.name == bucket)) is not None


@router.get("/{bucket}/objects", response_model=list[ObjectOut])
async def list_objects(name: str, bucket: str, prefix: str = "", session: AsyncSession = Depends(get_session)):
    b = await _bucket(session, name, bucket)
    return await run_in_threadpool(s3_admin.list_objects, b.name, prefix, 200)


@router.get("/{bucket}/browse", response_model=BrowseOut)
async def browse(
    name: str, bucket: str, prefix: str = "", token: str | None = None, session: AsyncSession = Depends(get_session)
):
    b = await _bucket(session, name, bucket)
    if prefix:
        try:
            naming.object_key(prefix)
        except ValueError as e:
            raise HTTPException(422, "잘못된 경로") from e
    r = await run_in_threadpool(s3_admin.browse, b.name, prefix, token, 200)
    return BrowseOut(bucket=b.name, prefix=prefix, **r)


@router.get("/{bucket}/download-url", response_model=PresignOut)
async def download_url(
    name: str, bucket: str, key: str, inline: bool = False,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """관리자가 콘솔에서 파일을 열거나 내려받을 때 쓰는 2분짜리 링크."""
    b = await _bucket(session, name, bucket)
    try:
        key = naming.object_key(key)
    except ValueError as e:
        raise HTTPException(422, "잘못된 객체 키") from e
    try:
        url, expires_at = await run_in_threadpool(s3_admin.presign_get, b.name, key, 120, not inline)
    except s3_admin.ObjectNotFound:
        raise HTTPException(404, "그런 객체가 없어요") from None
    await audit.record(session, actor, "bucket.download", f"{b.name}/{key}", inline=inline)
    return PresignOut(url=url, expires_at=expires_at)


@router.post("/{bucket}/presign", response_model=PresignOut)
async def presign(
    name: str, bucket: str, body: PresignRequest,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    b = await _bucket(session, name, bucket)
    try:
        key = naming.object_key(body.key)
    except ValueError as e:
        raise HTTPException(422, "잘못된 객체 키") from e
    try:
        url, expires_at = await run_in_threadpool(s3_admin.presign_get, b.name, key, body.expires_seconds, body.download)
    except s3_admin.ObjectNotFound:
        raise HTTPException(404, "그런 객체가 없어요") from None
    # 서명 URL 은 회수할 수 없으므로 누가 무엇을 언제까지 공개했는지 남긴다 (URL 자체는 남기지 않음)
    await audit.record(session, actor, "bucket.presign", f"{b.name}/{key}", expires_at=expires_at.isoformat(),
                       download=body.download)
    return PresignOut(url=url, expires_at=expires_at)


def _key(key: str) -> str:
    try:
        key = naming.object_key(key)
    except ValueError as e:
        raise HTTPException(422, "잘못된 객체 키") from e
    if key.endswith("/") or key.startswith("/") or "//" in key:
        raise HTTPException(422, "파일 이름이 비었거나 경로가 이상해요")
    return key


@router.put("/{bucket}/objects", response_model=ObjectOut, status_code=201)
async def upload_object(
    name: str, bucket: str, key: str, request: Request, overwrite: bool = False,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """본문 = 파일 그대로 (octet-stream). 임시 파일로 받은 뒤 RustFS 로 올린다."""
    s = get_settings()
    b = await _bucket(session, name, bucket)
    key = _key(key)
    if not overwrite and await run_in_threadpool(s3_admin.object_exists, b.name, key):
        raise HTTPException(409, "같은 이름의 파일이 있어요")
    ctype = request.headers.get("x-file-type") or None
    fd, path = tempfile.mkstemp(prefix="upload-", dir=s.restore_tmp_dir)
    size = 0
    try:
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > s.restore_max_bytes:
                    raise HTTPException(413, f"파일이 너무 커요 (최대 {s.restore_max_bytes // 1024**2} MB)")
                f.write(chunk)
        await run_in_threadpool(s3_admin.upload_file, b.name, key, path, ctype)
    except HTTPException:
        raise
    except Exception as e:
        await audit.record(session, actor, "object.upload", f"{b.name}/{key}", ok=False, error=str(e))
        raise HTTPException(500, "업로드 실패 (원인은 감사 로그에 있어요)") from e
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    await audit.record(session, actor, "object.upload", f"{b.name}/{key}", size=size, overwrite=overwrite)
    from datetime import UTC, datetime
    return ObjectOut(key=key, size=size, last_modified=datetime.now(UTC))


@router.delete("/{bucket}/objects", status_code=204)
async def delete_object(
    name: str, bucket: str, key: str,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    b = await _bucket(session, name, bucket)
    key = _key(key)
    try:
        await run_in_threadpool(s3_admin.delete_object, b.name, key)
    except Exception as e:
        await audit.record(session, actor, "object.delete", f"{b.name}/{key}", ok=False, error=str(e))
        raise HTTPException(500, "삭제 실패 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "object.delete", f"{b.name}/{key}", versioned=b.versioning)
