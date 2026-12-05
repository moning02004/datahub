"""설정 화면: 재시작 없이 바꾸는 콘솔 설정 (services/app_settings.py).

- 버저닝 버킷의 이전 버전 보관 일수 (PUT).
- 시스템 정보·보안 점검 (GET /system, 읽기 전용 — 바꾸려면 .env).

보관 일수는 저장하면 콘솔의 버저닝 버킷 전부에 RustFS 수명 주기 규칙을 다시 넣는다
(같은 값으로 다시 저장 = 전체 다시 적용). 일부 버킷이 실패해도 설정은 저장되고, 실패한 버킷을 응답·감사 로그에 남긴다.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import Bucket
from ..schemas import SettingsIn, SettingsOut, SettingsSaved, SystemInfo
from ..services import app_settings, limits, progress, s3_admin, security

router = APIRouter(prefix="/settings", tags=["settings"])


async def _out(session: AsyncSession) -> SettingsOut:
    return SettingsOut(
        bucket_version_days=await app_settings.version_days(session),
        bucket_version_days_env=get_settings().bucket_version_days,
        versioned_buckets=await session.scalar(select(func.count()).select_from(Bucket).where(Bucket.versioning.is_(True))),
    )


@router.get("", response_model=SettingsOut)
async def get_settings_view(session: AsyncSession = Depends(get_session)):
    return await _out(session)


@router.get("/system", response_model=SystemInfo)
async def system_info():
    """시스템 정보와 보안 점검 (읽기 전용). 서비스가 멈춰도 화면이 같이 멈추지 않게 점검은 시간 제한 안에서."""
    s = get_settings()
    return SystemInfo(
        version=s.app_version, public_host=s.public_host, pg_port=s.pg_port, mysql_port=s.mysql_port,
        s3_endpoint=s.s3_public_url, s3_region=s.s3_region, app_host_pattern=s.app_host_pattern,
        session_hours=s.session_hours, cookie_secure=s.cookie_secure,
        security=await limits.measure(security.checks(), "security checks"),
    )


@router.put("", response_model=SettingsSaved)
async def save_settings(
    body: SettingsIn, request: Request,
    session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor),
):
    op = progress.begin(request)
    days = body.bucket_version_days
    old = await app_settings.version_days(session)
    try:
        async with op.step("설정 저장 (commit)"):
            await app_settings.set_value(session, app_settings.VERSION_DAYS, days)
            audit.add(session, actor, "settings.update", app_settings.VERSION_DAYS, old=old, new=days)
            await session.commit()
    except Exception as e:
        await session.rollback()
        await audit.record(session, actor, "settings.update", app_settings.VERSION_DAYS, ok=False,
                           old=old, new=days, error=str(e), steps=op.summary())
        raise HTTPException(500, "설정을 저장하지 못했어요 (원인은 감사 로그에 있어요)") from e

    names = list(await session.scalars(select(Bucket.name).where(Bucket.versioning.is_(True)).order_by(Bucket.name)))
    applied, failed, errors = [], [], {}
    for name in names:
        try:
            async with op.step(f"{name} 보관 규칙 " + (f"{days}일로" if days else "지우기 (계속 보관)")):
                await run_in_threadpool(s3_admin.enable_versioning, name, days)
            applied.append(name)
        except Exception as e:  # noqa: BLE001 — 나머지 버킷은 계속
            failed.append(name)
            errors[name] = str(e)[:300]
    if names:
        await audit.record(session, actor, "bucket.version_rules", f"{len(names)} buckets", ok=not failed,
                           days=days, applied=applied, failed=failed, steps=op.summary(),
                           **({"errors": errors} if errors else {}))
    return SettingsSaved(settings=await _out(session), applied=applied, failed=failed)
