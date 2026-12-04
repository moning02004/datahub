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
    monkeypatch.setattr(apps_router.s3_admin, "bucket_usage", lambda b, deadline=None: (0, 0))
    monkeypatch.setattr(apps_router.s3_admin, "issue_bucket_key",
                        lambda buckets, name, perm: (calls.append(("key.issue", tuple(buckets), perm)) or ("AKTEST", "SECRET")))
    monkeypatch.setattr(apps_router.s3_admin, "revoke_key", lambda ak: calls.append(("key.revoke", ak)))
    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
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
    assert body["credentials"]["env"]["S3_ACCESS_KEY_ID"] == "AKTEST"
    assert ("key.issue", ("blog-files",), "rw") in client.calls

    detail = client.get("/apps/blog").json()
    assert detail["db_engine"] == "postgres"
    assert [(b["name"], b["access"]) for b in detail["buckets"]] == [("blog-files", "private")]
    assert detail["db_users"][0]["role"] == "owner"
    assert detail["databases"][0]["name"] == "blog" and detail["databases"][0]["primary"] is True
    assert detail["db_users"][0]["grants"] == [{"database": "blog", "role": "owner"}]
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


@pytest.fixture
def fake_s3(client, monkeypatch):
    s3 = apps_router.s3_admin
    state = {"buckets": set(), "public": set(), "objects": {("shop-files", "docs/a.pdf")}}

    def create(b, v=False):
        state["buckets"].add(b)

    def delete(b):
        state["buckets"].discard(b)

    def set_public(b, on):
        (state["public"].add if on else state["public"].discard)(b)

    def presign(b, key, expires, download=False):
        from datetime import UTC, datetime, timedelta
        if (b, key) not in state["objects"]:
            raise s3.ObjectNotFound(key)
        return f"http://s3.test/{b}/{key}?X-Amz-Expires={expires}", datetime.now(UTC) + timedelta(seconds=expires)

    monkeypatch.setattr(s3, "create_bucket", create)
    monkeypatch.setattr(s3, "delete_bucket", delete)
    monkeypatch.setattr(s3, "set_public_read", set_public)
    monkeypatch.setattr(s3, "presign_get", presign)
    monkeypatch.setattr(s3, "object_exists", lambda b, k: (b, k) in state["objects"])
    monkeypatch.setattr(s3, "upload_file", lambda b, k, path, ct: state["objects"].add((b, k)) or state.setdefault("uploaded", {}).__setitem__(k, (open(path, "rb").read(), ct)))
    monkeypatch.setattr(s3, "delete_object", lambda b, k: state["objects"].discard((b, k)))
    monkeypatch.setattr(s3, "browse", lambda b, prefix="", token=None, limit=200: {
        "prefixes": [f"{prefix}docs/"] if not prefix else [],
        "objects": [{"key": k, "size": 3, "last_modified": "2026-12-01T00:00:00Z"}
                    for bb, k in state["objects"] if bb == b and k.startswith(prefix) and "/" not in k[len(prefix):]],
        "next_token": None})
    return state


def test_create_app_with_private_and_public_buckets(client, fake_s3):
    r = client.post("/apps", json={"name": "shop", "db_engine": None, "buckets": [
        {"suffix": "files"}, {"suffix": "public", "access": "public"}, {"suffix": "logs"}]})
    assert r.status_code == 201, r.text
    env = r.json()["credentials"]["env"]
    assert env["S3_BUCKET"] == "shop-files" and env["S3_PUBLIC_BUCKET"] == "shop-public"
    assert env["S3_PUBLIC_URL"].endswith("/shop-public") and env["S3_BUCKET_LOGS"] == "shop-logs"
    assert fake_s3["public"] == {"shop-public"}  # 공개 정책은 공개 버킷에만
    detail = client.get("/apps/shop").json()
    pub = next(b for b in detail["buckets"] if b["name"] == "shop-public")
    assert pub["access"] == "public" and pub["public_url"].endswith("/shop-public")
    assert next(b for b in detail["buckets"] if b["name"] == "shop-files")["public_url"] is None


def test_public_policy_failure_rolls_back_buckets(client, fake_s3, monkeypatch):
    def boom(b, on):
        raise RuntimeError("policy denied")

    monkeypatch.setattr(apps_router.s3_admin, "set_public_read", boom)
    r = client.post("/apps", json={"name": "shop", "db_engine": None, "buckets": [
        {"suffix": "files"}, {"suffix": "public", "access": "public"}]})
    assert r.status_code == 500
    assert fake_s3["buckets"] == set()  # 먼저 만든 버킷까지 정리


def test_key_failure_rolls_back(client, fake_s3, monkeypatch):
    def boom(buckets, name, perm):
        raise RuntimeError("admin api down")

    monkeypatch.setattr(apps_router.s3_admin, "issue_bucket_key", boom)
    assert client.post("/apps", json={"name": "shop", "db_engine": None}).status_code == 500
    assert fake_s3["buckets"] == set() and client.get("/apps/shop").status_code == 404


def test_bucket_name_rules(client, fake_s3):
    dup = {"name": "shop", "db_engine": None, "buckets": [{"suffix": "files"}, {"suffix": "files"}]}
    assert client.post("/apps", json=dup).status_code == 422
    for bad in ("Files", "-x", "x-", "a_b", "x" * 22):
        r = client.post("/apps", json={"name": "shop", "db_engine": None, "buckets": [{"suffix": bad}]})
        assert r.status_code == 422, bad
    assert fake_s3["buckets"] == set()


def test_add_bucket_and_presign(client, fake_s3):
    client.post("/apps", json={"name": "shop", "db_engine": None})
    r = client.post("/apps/shop/buckets", json={"suffix": "public", "access": "public"})
    assert r.status_code == 201 and r.json()["public_url"]
    assert client.post("/apps/shop/buckets", json={"suffix": "public"}).status_code == 409

    # 공개 범위는 만들 때만 정한다 (바꾸는 API 없음)
    assert client.patch("/apps/shop/buckets/shop-public", json={"access": "private"}).status_code in (404, 405)
    assert "shop-public" in fake_s3["public"]

    r = client.post("/apps/shop/buckets/shop-files/presign", json={"key": "docs/a.pdf", "expires_seconds": 600})
    assert r.status_code == 200 and "X-Amz-Expires=600" in r.json()["url"]
    assert client.post("/apps/shop/buckets/shop-files/presign", json={"key": "nope"}).status_code == 404
    assert client.post("/apps/shop/buckets/shop-files/presign",
                       json={"key": "a", "expires_seconds": 8 * 24 * 3600}).status_code == 422  # 최대 7일
    assert client.post("/apps/shop/buckets/shop-files/presign", json={"key": "a\nb"}).status_code == 422

    actions = [a["action"] for a in client.get("/audit").json()]
    assert actions[:2] == ["bucket.presign", "bucket.create"]


def test_browse_and_download(client, fake_s3):
    client.post("/apps", json={"name": "shop", "db_engine": None})
    root = client.get("/apps/shop/buckets/shop-files/browse").json()
    assert root["prefixes"] == ["docs/"] and root["objects"] == []
    docs = client.get("/apps/shop/buckets/shop-files/browse", params={"prefix": "docs/"}).json()
    assert [o["key"] for o in docs["objects"]] == ["docs/a.pdf"]
    assert client.get("/apps/shop/buckets/other-files/browse").status_code == 404  # 다른 앱 버킷
    r = client.get("/apps/shop/buckets/shop-files/download-url", params={"key": "docs/a.pdf"})
    assert r.status_code == 200 and "X-Amz-Expires=120" in r.json()["url"]
    assert client.get("/apps/shop/buckets/shop-files/download-url", params={"key": "nope"}).status_code == 404
    assert client.get("/audit").json()[0]["action"] == "bucket.download"


def test_upload_and_delete_object(client, fake_s3, monkeypatch, tmp_path):
    from app.config import Settings
    up = tmp_path / "uploads"
    up.mkdir()
    monkeypatch.setattr("app.routers.buckets.get_settings", lambda: Settings(restore_tmp_dir=str(up), restore_max_bytes=100))
    client.post("/apps", json={"name": "shop", "db_engine": None})
    url = "/apps/shop/buckets/shop-files/objects"
    r = client.put(url, params={"key": "img/새 사진.png"}, content=b"PNG!", headers={"x-file-type": "image/png"})
    assert r.status_code == 201 and r.json()["size"] == 4
    assert fake_s3["uploaded"]["img/새 사진.png"] == (b"PNG!", "image/png")
    assert client.put(url, params={"key": "img/새 사진.png"}, content=b"x").status_code == 409  # 덮어쓰기 확인
    assert client.put(url, params={"key": "img/새 사진.png", "overwrite": True}, content=b"x").status_code == 201
    assert client.put(url, params={"key": "big"}, content=b"x" * 101).status_code == 413
    for bad in ("folder/", "/abs", "a//b", "a\nb"):
        assert client.put(url, params={"key": bad}, content=b"x").status_code == 422, bad
    assert list(up.iterdir()) == []  # 임시 파일 정리
    assert client.delete(url, params={"key": "img/새 사진.png"}).status_code == 204
    assert ("shop-files", "img/새 사진.png") not in fake_s3["objects"]
    actions = [a["action"] for a in client.get("/audit").json()[:2]]
    assert actions == ["object.delete", "object.upload"]
