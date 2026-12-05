import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import exc as sa_exc
from sqlalchemy.engine import make_url

from .config import get_settings
from .db import init_db
from .deps import current_actor
from .services import mysql_admin, pg_admin
from .routers import apps, audit, auth, buckets, catalog, db_users, health, keys, ops, overview, restore, settings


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
    if not get_settings().console_url.startswith("postgresql"):
        return
    for name, fn in (("pg harden", pg_admin.harden), ("pg temp logins", pg_admin.sweep_temp_logins),
                     ("mysql temp users", mysql_admin.sweep_temp_users)):
        try:
            r = await fn()
            if r:
                log.warning("startup cleanup %s: %s", name, r)
        except Exception as e:  # noqa: BLE001
            log.warning("startup cleanup %s failed: %s", name, e)
    await security_warnings()


async def security_warnings() -> list[str]:
    """배포 설정 점검 (바꾸지는 않고 경고만 — 잘못 바꾸면 관리자 접속이 끊긴다). README '권한 최소화' 참고."""
    s = get_settings()
    out = []
    if make_url(s.console_url).username == s.pg_superuser:
        out.append("콘솔 메타DB 에 PG 슈퍼유저로 접속 중: .env 에 CONSOLE_DB_PASSWORD 를 설정하세요")
    for msg, check in (("Postgres 슈퍼유저가 모든 주소에서 접속 가능 (pg_hba)", pg_admin.superuser_reachable_from_anywhere),
                       ("MySQL root 접속 허용 호스트가 와일드카드('%' 등): api 고정 IP(CONSOLE_API_IP)로 제한하세요",
                        mysql_admin.root_from_anywhere)):
        try:
            if await check():
                out.append(msg)
        except Exception as e:  # noqa: BLE001
            log.info("security check skipped (%s): %s", msg, e)
    for m in out:
        log.warning("보안 점검: %s", m)
    return out


async def ensure_console_database() -> None:
    """콘솔 메타DB 준비 (슈퍼유저 연결로). 첫 기동이면 DB 를 만들고, 전용 역할(CONSOLE_DB_USER)을 쓰면
    역할을 만들거나 속성·비밀번호를 맞추고, DB·객체 소유권을 그 역할로 옮긴다 (기존 배포 이전 포함)."""
    s = get_settings()
    url = make_url(s.console_url)
    if not url.drivername.startswith("postgresql"):
        return  # 테스트/로컬 sqlite
    dbname, user = url.database, url.username
    dedicated = user != s.pg_superuser
    if dedicated:
        if not (url.password or "").isalnum():
            raise RuntimeError("CONSOLE_DB_PASSWORD 는 영숫자만 쓸 수 있어요 (.env.example 의 생성 명령 참고)")
        if await pg_admin.console_role_in_ledger(dbname, user):
            raise RuntimeError(f"CONSOLE_DB_USER={user} 은(는) 콘솔에 등록된 앱 계정 이름이에요. 다른 이름을 쓰세요 "
                               "(그대로 두면 그 계정의 비밀번호·속성을 덮어쓰고 콘솔 DB 소유자로 만든다)")
        await pg_admin.ensure_console_role(user, url.password)
    async with pg_admin.connect() as c:
        if not await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", dbname):
            owner = f" OWNER {pg_admin.pg_ident(user)}" if dedicated else ""
            await c.execute(f"CREATE DATABASE {pg_admin.pg_ident(dbname)}{owner}")
    if dedicated:
        moved = await pg_admin.adopt_console_database(dbname, user)
        if moved:
            log.warning("console DB 객체 소유권을 %s 로 옮김: %s", user, ", ".join(moved))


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

# 메타DB(또는 다른 서비스)가 응답하지 않을 때: 라우터가 처리하지 않은 시간 초과·접속 실패는 500 대신 503.
# db.py 의 시간 제한(CONSOLE_DB_TIMEOUT 등) 안에 이 응답이 나간다. 원문은 로그에만.
@app.exception_handler(TimeoutError)
@app.exception_handler(ConnectionError)
@app.exception_handler(sa_exc.TimeoutError)
@app.exception_handler(sa_exc.OperationalError)
@app.exception_handler(sa_exc.InterfaceError)
async def meta_db_unavailable(request: Request, e: Exception):
    log.warning("service unavailable on %s %s: %r", request.method, request.url.path, e)
    return JSONResponse({"detail": "콘솔 DB 또는 서비스가 응답하지 않아요. 잠시 후 다시 시도해 주세요"}, status_code=503)

# 로그인 없이: health, auth. 나머지는 전부 로그인 필요
app.include_router(health.router)
app.include_router(auth.router)
_protected = [Depends(current_actor)]
for r in (overview.router, apps.router, buckets.router, db_users.router, keys.router, catalog.router,
          audit.router, restore.router, ops.router, settings.router):
    app.include_router(r, dependencies=_protected)
