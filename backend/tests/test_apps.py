"""외부 서비스(Postgres/MySQL/RustFS)를 가짜로 바꾸고 프로비저닝 흐름만 검증한다."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as dbmod
from app.main import app
from app.routers import apps as apps_router


@pytest.fixture
def client(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def init():
        async with engine.begin() as c:
            await c.run_sync(dbmod.Base.metadata.create_all)

    asyncio.run(init())

    async def session_override():
        async with Session() as s:
            yield s

    async def noop_init():
        return None

    monkeypatch.setattr("app.main.init_db", noop_init)
    monkeypatch.setattr("app.main.ensure_console_database", noop_init)
    app.dependency_overrides[dbmod.get_session] = session_override

    calls = []

    async def create_pg(db, user, pw):
        calls.append(("pg.create", db))

    async def drop_pg(db, user):
        calls.append(("pg.drop", db))

    async def sizes():
        return {}

    monkeypatch.setattr(apps_router.pg_admin, "create_app_db", create_pg)
    monkeypatch.setattr(apps_router.pg_admin, "drop_app_db", drop_pg)
    monkeypatch.setattr(apps_router.pg_admin, "database_sizes", sizes)
    monkeypatch.setattr(apps_router.mysql_admin, "database_sizes", sizes)
    monkeypatch.setattr(apps_router.s3_admin, "bucket_usage", lambda b: (0, 0))
    with TestClient(app) as c:
        c.calls = calls
        yield c
    app.dependency_overrides.clear()


def test_create_app_with_db_and_bucket(client, monkeypatch):
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False: client.calls.append(("s3.create", b)))
    r = client.post("/apps", json={"name": "blog", "db_engine": "postgres"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["credentials"]["env"]["S3_BUCKET"] == "blog-files"
    assert "DATABASE_URL" in body["credentials"]["env"]
    assert any("액세스 키" in n for n in body["credentials"]["notes"])  # 키 발급은 아직 TODO

    detail = client.get("/apps/blog").json()
    assert detail["db_engine"] == "postgres" and detail["bucket"] == "blog-files"
    assert detail["db_users"][0]["role"] == "owner"
    assert client.post("/apps", json={"name": "blog"}).status_code == 409


def test_failure_rolls_back(client, monkeypatch):
    def boom(b, v=False):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", boom)
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres"})
    assert r.status_code == 500
    assert ("pg.drop", "shop") in client.calls  # 먼저 만든 DB가 정리됨
    assert client.get("/apps/shop").status_code == 404
    log = client.get("/audit").json()
    assert log[0]["action"] == "app.create" and log[0]["ok"] is False


def test_invalid_name_rejected(client):
    assert client.post("/apps", json={"name": "Bad Name"}).status_code == 422
