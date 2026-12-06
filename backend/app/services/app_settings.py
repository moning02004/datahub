"""화면에서 바꾸는 콘솔 설정 (콘솔 DB settings 테이블). 재시작 없이 바로 적용된다.

저장한 값이 없으면 환경변수(.env)의 값을 기본으로 쓴다 → 처음 배포는 .env 로, 그 뒤는 설정 화면에서.

주소(S3·RustFS 콘솔·DB 호스트)는 동기 코드(config.Settings 속성, boto3)에서도 읽어야 해서 프로세스 메모리에 둔다:
요청마다 db.get_session 이 TTL(30초)이 지났으면 다시 읽고, 저장하면 바로 바꾼다 (api 가 여러 개면 최대 30초 늦게 반영).
"""

import logging
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..models import Setting

VERSION_DAYS = "bucket_version_days"
MAX_VERSION_DAYS = 3650

# 주소 (빈 값 = .env 기본값)
S3_PUBLIC = "s3_public_endpoint"  # 앱·서명 URL·공개 URL 에 쓰는 S3 API 주소 (예: https://fs-api.example.com)
RUSTFS_CONSOLE = "rustfs_console_url"  # RustFS 웹 콘솔 주소 (예: https://fs.example.com) — 화면에 링크로
DB_HOST = "db_host"  # 앱에 내려주는 DB 호스트 (예: db.example.com 또는 192.168.0.10)
DB_PORT_PG = "db_port_postgres"  # 앱에 내려주는 포트 (TCP 프록시로 다른 포트를 열었을 때, 예: 15432)
DB_PORT_MYSQL = "db_port_mysql"
ADDRESS_KEYS = (S3_PUBLIC, RUSTFS_CONSOLE, DB_HOST, DB_PORT_PG, DB_PORT_MYSQL)
TTL = 30.0

log = logging.getLogger(__name__)
_cache: dict[str, str] = {}
_loaded = -TTL


def cached(key: str) -> str | None:
    """메모리에 올린 주소 설정 (없으면 None → .env 기본값)."""
    return _cache.get(key) or None


def remember(key: str, value: str | None) -> None:
    if value:
        _cache[key] = value
    else:
        _cache.pop(key, None)


async def refresh_if_stale(session: AsyncSession) -> None:
    """TTL 이 지났으면 주소 설정을 다시 읽는다. 실패해도 요청은 계속 (지난 값 사용)."""
    global _loaded
    now = time.monotonic()
    if now - _loaded < TTL:
        return
    _loaded = now
    try:
        rows = (await session.scalars(select(Setting).where(Setting.key.in_(ADDRESS_KEYS)))).all()
        fresh = {r.key: r.value.get("v") for r in rows if isinstance(r.value.get("v"), str) and r.value.get("v")}
        _cache.clear()
        _cache.update(fresh)
    except Exception as e:  # noqa: BLE001
        log.info("settings refresh skipped: %s", e)
    finally:
        try:
            await session.rollback()  # 읽기 트랜잭션을 닫아 둔다 (핸들러가 새로 시작하게)
        except Exception:  # noqa: BLE001
            pass


async def saved(session: AsyncSession, key: str) -> str:
    v = await _get(session, key)
    return v if isinstance(v, str) else ""


async def _get(session: AsyncSession, key: str):
    row = await session.scalar(select(Setting).where(Setting.key == key))
    return None if row is None else row.value.get("v")


async def version_days(session: AsyncSession) -> int:
    """버저닝 버킷의 이전 버전 보관 일수 (0 = 계속 보관)."""
    v = await _get(session, VERSION_DAYS)
    return int(v) if isinstance(v, int) else get_settings().bucket_version_days


async def set_value(session: AsyncSession, key: str, value) -> None:
    """같은 트랜잭션에 넣기만 한다 (commit 은 호출한 쪽)."""
    row = await session.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        session.add(Setting(key=key, value={"v": value}))
    else:
        row.value = {"v": value}
