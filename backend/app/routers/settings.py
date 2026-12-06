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
from ..models import Bucket, ConsoleUser
import re

from ..schemas import Addresses, AddressesOut, SettingsIn, SettingsOut, SettingsSaved, SystemInfo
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
async def system_info(session: AsyncSession = Depends(get_session)):
    """시스템 정보와 보안 점검 (읽기 전용). 서비스가 멈춰도 화면이 같이 멈추지 않게 점검은 시간 제한 안에서."""
    s = get_settings()
    found = await limits.measure(security.checks(), "security checks")
    if found is not None:
        no_mfa = list(await session.scalars(select(ConsoleUser.username).where(
            ConsoleUser.role == "owner", ConsoleUser.totp_secret.is_(None)).order_by(ConsoleUser.id)))
        if no_mfa:
            found.append(f"2단계 인증을 켜지 않은 최고관리자: {', '.join(no_mfa)} (설정 > 계정 ⋮ 메뉴에서 켜세요)")
    return SystemInfo(
        version=s.app_version, public_host=s.db_public_host, rustfs_console=s.rustfs_console,
        pg_port=s.db_public_pg_port, mysql_port=s.db_public_mysql_port,
        s3_endpoint=s.s3_public_url, s3_region=s.s3_region, app_host_pattern=s.app_host_pattern,
        session_hours=s.session_hours, cookie_secure=s.cookie_secure,
        security=found,
    )


_URL = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")
_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


async def _addresses(session: AsyncSession) -> AddressesOut:
    s = get_settings()
    return AddressesOut(
        s3_public_endpoint=await app_settings.saved(session, app_settings.S3_PUBLIC),
        rustfs_console_url=await app_settings.saved(session, app_settings.RUSTFS_CONSOLE),
        db_host=await app_settings.saved(session, app_settings.DB_HOST),
        db_port_postgres=await app_settings.saved(session, app_settings.DB_PORT_PG),
        db_port_mysql=await app_settings.saved(session, app_settings.DB_PORT_MYSQL),
        default_s3_public_endpoint=(s.s3_public_endpoint or f"http://{s.public_host}:9000").rstrip("/"),
        default_rustfs_console_url=s.rustfs_console_url, default_db_host=s.public_host,
        default_db_port_postgres=str(s.pg_port), default_db_port_mysql=str(s.mysql_port),
    )


@router.get("/addresses", response_model=AddressesOut)
async def get_addresses(session: AsyncSession = Depends(get_session)):
    return await _addresses(session)


@router.put("/addresses", response_model=AddressesOut)
async def save_addresses(body: Addresses, session: AsyncSession = Depends(get_session),
                         actor: str = Depends(current_actor)):
    """S3(fs-api)·RustFS 콘솔(fs)·DB 호스트 주소. 빈 값이면 .env 기본값. 저장하면 바로 적용 (이미 만든 앱 설정은 그대로)."""
    vals = {app_settings.S3_PUBLIC: body.s3_public_endpoint.strip().rstrip("/"),
            app_settings.RUSTFS_CONSOLE: body.rustfs_console_url.strip().rstrip("/"),
            app_settings.DB_HOST: body.db_host.strip(),
            app_settings.DB_PORT_PG: body.db_port_postgres.strip(),
            app_settings.DB_PORT_MYSQL: body.db_port_mysql.strip()}
    for key in (app_settings.DB_PORT_PG, app_settings.DB_PORT_MYSQL):
        if vals[key] and not (vals[key].isdigit() and 1 <= int(vals[key]) <= 65535):
            raise HTTPException(422, "포트는 1~65535 숫자예요")
    for key in (app_settings.S3_PUBLIC, app_settings.RUSTFS_CONSOLE):
        if vals[key] and not _URL.match(vals[key]):
            raise HTTPException(422, "주소는 http:// 또는 https:// 로 시작하고 경로 없이 적어 주세요 (예: https://fs-api.example.com)")
    if vals[app_settings.DB_HOST] and not _HOST.match(vals[app_settings.DB_HOST]):
        raise HTTPException(422, "DB 호스트는 도메인이나 IP 만 적어 주세요 (예: db.example.com)")
    old = (await _addresses(session)).model_dump(include=set(vals))
    for key, v in vals.items():
        await app_settings.set_value(session, key, v)
    audit.add(session, actor, "settings.addresses", "addresses", old=old, new=vals)
    await session.commit()
    for key, v in vals.items():
        app_settings.remember(key, v)
    return await _addresses(session)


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
