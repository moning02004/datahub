from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from .config import get_settings
from .db import init_db
from .deps import current_actor
from .services import pg_admin
from .routers import apps, audit, auth, buckets, catalog, db_users, health, keys, overview, restore


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await ensure_console_database()
    await init_db()
    yield


async def ensure_console_database() -> None:
    """콘솔 메타데이터 DB가 없으면 관리 대상 Postgres 안에 만든다 (첫 기동용)."""
    url = get_settings().console_database_url
    if not url.startswith("postgresql"):
        return  # 테스트/로컬 sqlite
    dbname = url.rsplit("/", 1)[-1].split("?")[0]
    async with pg_admin.connect() as c:
        if not await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", dbname):
            await c.execute(f"CREATE DATABASE {pg_admin.pg_ident(dbname)}")


app = FastAPI(title="homelab data console", lifespan=lifespan)
# 로그인 없이: health, auth. 나머지는 전부 로그인 필요
app.include_router(health.router)
app.include_router(auth.router)
_protected = [Depends(current_actor)]
for r in (overview.router, apps.router, buckets.router, db_users.router, keys.router, catalog.router,
          audit.router, restore.router):
    app.include_router(r, dependencies=_protected)
