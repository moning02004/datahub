import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from .config import get_settings
from .db import init_db
from .deps import current_actor
from .services import mysql_admin, pg_admin
from .routers import apps, audit, auth, buckets, catalog, db_users, health, keys, overview, restore


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await ensure_console_database()
    await init_db()
    await startup_hardening()
    yield


async def startup_hardening() -> None:
    """보안 정리 (실패해도 기동은 계속): 콘솔 DB 접속 제한, 남은 덤프 복원용 임시 계정 삭제."""
    removed = sweep_upload_temp_files()
    if removed:
        log.warning("startup cleanup: removed %d leftover upload temp files", removed)
    if not get_settings().console_database_url.startswith("postgresql"):
        return
    for name, fn in (("pg harden", pg_admin.harden), ("pg temp logins", pg_admin.sweep_temp_logins),
                     ("mysql temp users", mysql_admin.sweep_temp_users)):
        try:
            r = await fn()
            if r:
                log.warning("startup cleanup %s: %s", name, r)
        except Exception as e:  # noqa: BLE001
            log.warning("startup cleanup %s failed: %s", name, e)


async def ensure_console_database() -> None:
    """콘솔 메타데이터 DB가 없으면 관리 대상 Postgres 안에 만든다 (첫 기동용)."""
    url = get_settings().console_database_url
    if not url.startswith("postgresql"):
        return  # 테스트/로컬 sqlite
    dbname = url.rsplit("/", 1)[-1].split("?")[0]
    async with pg_admin.connect() as c:
        if not await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", dbname):
            await c.execute(f"CREATE DATABASE {pg_admin.pg_ident(dbname)}")


log = logging.getLogger("console")


def sweep_upload_temp_files() -> int:
    """이전 프로세스가 남긴 업로드 임시 파일(덤프·버킷 파일 전체가 들어 있음) 삭제. 기동 시엔 진행 중인 업로드가 없다."""
    import glob
    import os
    import tempfile

    d = get_settings().restore_tmp_dir or tempfile.gettempdir()
    n = 0
    for pattern in ("restore-*.dump", "upload-*"):
        for path in glob.glob(os.path.join(d, pattern)):
            try:
                os.unlink(path)
                n += 1
            except OSError:
                pass
    return n

CSRF_HEADER = b"x-console-request"


class RequireConsoleHeader:
    """CSRF 방지: 상태를 바꾸는 요청(POST/PUT/PATCH/DELETE)은 `X-Console-Request: 1` 헤더가 있어야 한다.
    다른 출처의 페이지는 CORS 사전 요청 없이 사용자 지정 헤더를 붙일 수 없다. SameSite=Lax 쿠키만으로는
    같은 사이트(같은 도메인의 다른 홈랩 서비스)에서 오는 폼 전송을 막지 못하기 때문에 둔다.
    (순수 ASGI 미들웨어라 업로드 본문을 버퍼링하지 않는다)"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            if dict(scope["headers"]).get(CSRF_HEADER) != b"1":
                body = json.dumps({"detail": "요청 헤더가 없어요 (X-Console-Request)"}, ensure_ascii=False).encode()
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


app = FastAPI(title="homelab data console", lifespan=lifespan)
app.add_middleware(RequireConsoleHeader)
# 로그인 없이: health, auth. 나머지는 전부 로그인 필요
app.include_router(health.router)
app.include_router(auth.router)
_protected = [Depends(current_actor)]
for r in (overview.router, apps.router, buckets.router, db_users.router, keys.router, catalog.router,
          audit.router, restore.router):
    app.include_router(r, dependencies=_protected)
