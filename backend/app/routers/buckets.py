"""앱 버킷 관리: 추가, 파일 탐색·업로드·삭제, 임시 공개 링크(서명 URL).

공개 범위(비공개/공개 읽기)는 버킷을 만들 때만 정한다. 나중에 바꾸면 비공개 파일이 실수로
공개되거나, 공개 주소를 쓰던 곳이 한꺼번에 깨지므로 바꾸는 API 를 두지 않는다.

- 공개(public): 익명 GetObject 허용 버킷 정책. 객체 URL 을 아는 누구나 읽을 수 있다 (목록 조회는 불가).
- 비공개(private): 정책 없음. 필요할 때 서명 URL 로 특정 객체만 잠깐(최대 7일) 공개한다.
  서명 URL 은 만료 전에는 회수할 수 없다 → 짧게 쓰고, 발급은 감사 로그에 남긴다.

버저닝: 만들 때 켜거나 나중에 켤 수 있고 끌 수는 없다 (S3 와 같음). 덮어쓰거나 지운 파일의 이전 버전이 남아
BUCKET_VERSION_DAYS 동안 되돌릴 수 있다. 공개 버킷이어도 익명으로는 최신 버전만 읽힌다
(versionId 를 붙인 요청은 GetObjectVersion 권한이 필요 → 공개 정책에 없음, RustFS 1.0.7 에서 403 확인).
"""

import os
import re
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
from ..schemas import (
    VERSION_ID_PATTERN,
    BrowseOut,
    BucketCreate,
    BucketOut,
    DeletedOut,
    ObjectOut,
    ObjectRef,
    ObjectVersionOut,
    PresignOut,
    PresignRequest,
    VersionRef,
)
from ..services import app_settings, ledger, locks, naming, progress, s3_admin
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
        days = await app_settings.version_days(session)
        try:
            async with op.step(f"버킷 {bucket} 만들기"):
                await run_in_threadpool(s3_admin.create_bucket, bucket, body.versioning, days)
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
    return await bucket_out(b, days)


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


def _version_id(v: str | None) -> str | None:
    if v is not None and not re.match(VERSION_ID_PATTERN, v):
        raise HTTPException(422, "잘못된 버전 ID")
    return v


@router.get("/{bucket}/download-url", response_model=PresignOut)
async def download_url(
    name: str, bucket: str, key: str, inline: bool = False, version_id: str | None = None,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """관리자가 콘솔에서 파일(또는 그 이전 버전)을 열거나 내려받을 때 쓰는 2분짜리 링크."""
    b = await _bucket(session, name, bucket)
    version_id = _version_id(version_id)
    try:
        key = naming.object_key(key)
    except ValueError as e:
        raise HTTPException(422, "잘못된 객체 키") from e
    try:
        url, expires_at = await run_in_threadpool(s3_admin.presign_get, b.name, key, 120, not inline, version_id)
    except s3_admin.ObjectNotFound:
        raise HTTPException(404, "그런 객체가 없어요") from None
    await audit.record(session, actor, "bucket.download", f"{b.name}/{key}", inline=inline,
                       **({"version_id": version_id} if version_id else {}))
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


# ---------------------------------------------------------------- 버저닝


def _versioned(b: Bucket) -> Bucket:
    if not b.versioning:
        raise HTTPException(400, "버저닝이 켜진 버킷에서만 할 수 있어요")
    return b


@router.put("/{bucket}/versioning", response_model=BucketOut)
async def enable_versioning(
    name: str, bucket: str, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """버저닝 켜기 (끌 수 없음). 이미 켜져 있으면 보관 규칙만 다시 적용한다."""
    b = await _bucket(session, name, bucket)
    b_name, b_id, reapply = b.name, b.id, b.versioning
    days = await app_settings.version_days(session)
    try:
        await run_in_threadpool(s3_admin.enable_versioning, b_name, days)
        b.versioning = True
        await ledger.commit_verified(session, lambda c: _versioning_saved(b_id, c), f"versioning {b_name}")
    except Exception as e:
        await session.rollback()
        await audit.record(session, actor, "bucket.versioning", b_name, ok=False, reapply=reapply, error=str(e))
        # RustFS 에 켰는데 장부만 못 바꿨으면 다시 눌러도 된다 (켜기는 여러 번 해도 같다)
        raise HTTPException(500, "버저닝을 켜지 못했어요. 다시 시도하세요 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "bucket.versioning", b_name, app=name, reapply=reapply,
                       version_days=days)
    b = await session.scalar(select(Bucket).where(Bucket.id == b_id))
    return await bucket_out(b, days)


async def _versioning_saved(bucket_id: int, s: AsyncSession) -> bool:
    return bool(await s.scalar(select(Bucket.versioning).where(Bucket.id == bucket_id)))


@router.get("/{bucket}/versions", response_model=list[ObjectVersionOut])
async def object_versions(name: str, bucket: str, key: str, session: AsyncSession = Depends(get_session)):
    b = await _bucket(session, name, bucket)
    return await run_in_threadpool(s3_admin.object_versions, b.name, _key(key))


@router.get("/{bucket}/deleted", response_model=DeletedOut)
async def deleted_objects(name: str, bucket: str, prefix: str = "", session: AsyncSession = Depends(get_session)):
    """이 폴더에서 지워졌지만 되살릴 수 있는 파일."""
    b = _versioned(await _bucket(session, name, bucket))
    if prefix:
        try:
            naming.object_key(prefix)
        except ValueError as e:
            raise HTTPException(422, "잘못된 경로") from e
    return await run_in_threadpool(s3_admin.deleted_objects, b.name, prefix)


@router.post("/{bucket}/versions/restore", status_code=204)
async def restore_version(
    name: str, bucket: str, body: VersionRef,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """이전 버전을 최신으로 (지금 버전도 이전 버전으로 남는다)."""
    b = _versioned(await _bucket(session, name, bucket))
    b_name, key = b.name, _key(body.key)
    target = f"{b_name}/{key}"
    try:
        await run_in_threadpool(s3_admin.restore_version, b_name, key, body.version_id)
    except Exception as e:
        await audit.record(session, actor, "object.restore_version", target, ok=False, error=str(e),
                           version_id=body.version_id)
        raise HTTPException(500, "이전 버전으로 되돌리지 못했어요 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "object.restore_version", target, version_id=body.version_id)


@router.post("/{bucket}/undelete", status_code=204)
async def undelete(
    name: str, bucket: str, body: ObjectRef,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """지운 파일 되살리기 (지우기 바로 전 버전이 다시 보인다)."""
    b = _versioned(await _bucket(session, name, bucket))
    b_name, key = b.name, _key(body.key)
    try:
        await run_in_threadpool(s3_admin.undelete, b_name, key)
    except s3_admin.ObjectNotFound:
        raise HTTPException(404, "지워진 파일이 아니에요 (이미 되살렸거나 보관 기간이 지났어요)") from None
    except Exception as e:
        await audit.record(session, actor, "object.undelete", f"{b_name}/{key}", ok=False, error=str(e))
        raise HTTPException(500, "되살리지 못했어요 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "object.undelete", f"{b_name}/{key}")


@router.delete("/{bucket}/versions", status_code=204)
async def delete_version(
    name: str, bucket: str, key: str, version_id: str,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    """버전 하나를 영구 삭제 (되돌릴 수 없음). 최신 버전을 지우면 바로 전 버전이 최신이 된다."""
    b = _versioned(await _bucket(session, name, bucket))
    b_name, key, vid = b.name, _key(key), _version_id(version_id)
    try:
        await run_in_threadpool(s3_admin.delete_version, b_name, key, vid)
    except Exception as e:
        await audit.record(session, actor, "object.delete_version", f"{b_name}/{key}", ok=False, error=str(e),
                           version_id=vid)
        raise HTTPException(500, "버전을 지우지 못했어요 (원인은 감사 로그에 있어요)") from e
    await audit.record(session, actor, "object.delete_version", f"{b_name}/{key}", version_id=vid)
