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
    monkeypatch.setattr(apps_router.s3_admin, "revoke_key", lambda ak, missing_ok=False: calls.append(("key.revoke", ak)))
    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
        c.calls = calls
        yield c
    app.dependency_overrides.clear()


def test_create_app_with_db_and_bucket(client, monkeypatch):
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False, d=0: client.calls.append(("s3.create", b)))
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
    def boom(b, v=False, d=0):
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

    def create(b, v=False, d=0):
        state["buckets"].add(b)
        if v:
            state.setdefault("versioned", set()).add(b)

    def delete(b):
        state["buckets"].discard(b)

    def set_public(b, on):
        (state["public"].add if on else state["public"].discard)(b)

    def presign(b, key, expires, download=False, version_id=None):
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


# ---------------------------------------------------------------- 버저닝


@pytest.fixture
def fake_versions(fake_s3, monkeypatch):
    """파일 하나(shop-files/docs/a.pdf)의 버전: v2(최신 삭제 표시) · v1 — 지워진 상태."""
    s3 = apps_router.s3_admin
    from datetime import UTC, datetime
    t = datetime(2026, 12, 1, tzinfo=UTC)
    fake_s3["versions"] = [
        {"version_id": "v2", "size": 0, "last_modified": t, "latest": True, "delete_marker": True},
        {"version_id": "v1", "size": 3, "last_modified": t, "latest": False, "delete_marker": False}]
    calls = fake_s3.setdefault("vcalls", [])
    monkeypatch.setattr(s3, "enable_versioning", lambda b, d: calls.append(("enable", b)))
    monkeypatch.setattr(s3, "object_versions", lambda b, k: fake_s3["versions"] if k == "docs/a.pdf" else [])
    monkeypatch.setattr(s3, "deleted_objects", lambda b, prefix="": {
        "objects": [{"key": "docs/a.pdf", "deleted_at": t}] if prefix == "docs/" else [], "truncated": False})
    monkeypatch.setattr(s3, "restore_version", lambda b, k, v: calls.append(("restore", b, k, v)))

    def undelete(b, k):
        if k != "docs/a.pdf":
            raise s3.ObjectNotFound(k)
        calls.append(("undelete", b, k))

    monkeypatch.setattr(s3, "undelete", undelete)
    monkeypatch.setattr(s3, "delete_version", lambda b, k, v: calls.append(("delete_version", b, k, v)))
    return fake_s3


def test_versioning_on_public_bucket_at_create(client, fake_versions):
    r = client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False, "buckets": [
        {"suffix": "files"}, {"suffix": "public", "access": "public", "versioning": True}]})
    assert r.status_code == 201, r.text
    assert fake_versions["versioned"] == {"shop-public"}
    pub = next(b for b in client.get("/apps/shop").json()["buckets"] if b["name"] == "shop-public")
    assert pub["versioning"] is True and pub["version_days"] == 30


def test_enable_versioning_later(client, fake_versions):
    client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False})
    b = next(b for b in client.get("/apps/shop").json()["buckets"] if b["name"] == "shop-files")
    assert b["versioning"] is False and b["version_days"] is None
    # 버저닝 없는 버킷에선 되살리기 등 불가
    assert client.post("/apps/shop/buckets/shop-files/undelete", json={"key": "docs/a.pdf"}).status_code == 400
    r = client.put("/apps/shop/buckets/shop-files/versioning")
    assert r.status_code == 200, r.text
    assert r.json()["versioning"] is True and ("enable", "shop-files") in fake_versions["vcalls"]
    a = client.get("/audit").json()[0]
    assert a["action"] == "bucket.versioning" and a["detail"]["reapply"] is False
    # 이미 켜진 버킷에 다시 = 보관 규칙 다시 적용
    r = client.put("/apps/shop/buckets/shop-files/versioning")
    assert r.status_code == 200 and fake_versions["vcalls"].count(("enable", "shop-files")) == 2
    assert client.get("/audit").json()[0]["detail"]["reapply"] is True


def test_versions_restore_undelete_delete(client, fake_versions):
    client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False,
                               "buckets": [{"suffix": "files", "versioning": True}]})
    base = "/apps/shop/buckets/shop-files"
    vs = client.get(f"{base}/versions", params={"key": "docs/a.pdf"}).json()
    assert [(v["version_id"], v["delete_marker"]) for v in vs] == [("v2", True), ("v1", False)]
    assert client.get(f"{base}/deleted", params={"prefix": "docs/"}).json()["objects"][0]["key"] == "docs/a.pdf"

    assert client.post(f"{base}/undelete", json={"key": "docs/a.pdf"}).status_code == 204
    assert client.post(f"{base}/undelete", json={"key": "docs/b.pdf"}).status_code == 404
    assert client.post(f"{base}/versions/restore", json={"key": "docs/a.pdf", "version_id": "v1"}).status_code == 204
    assert client.delete(f"{base}/versions", params={"key": "docs/a.pdf", "version_id": "v1"}).status_code == 204
    assert fake_versions["vcalls"] == [("undelete", "shop-files", "docs/a.pdf"),
                                       ("restore", "shop-files", "docs/a.pdf", "v1"),
                                       ("delete_version", "shop-files", "docs/a.pdf", "v1")]
    actions = [x["action"] for x in client.get("/audit").json()[:3]]
    assert actions == ["object.delete_version", "object.restore_version", "object.undelete"]
    # 이전 버전 내려받기 링크도 감사 로그에 버전 ID 와 함께
    assert client.get(f"{base}/download-url", params={"key": "docs/a.pdf", "version_id": "v1"}).status_code == 200
    assert client.get("/audit").json()[0]["detail"]["version_id"] == "v1"


def test_version_id_and_key_validated(client, fake_versions):
    client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False,
                               "buckets": [{"suffix": "files", "versioning": True}]})
    base = "/apps/shop/buckets/shop-files"
    assert client.post(f"{base}/versions/restore", json={"key": "docs/a.pdf", "version_id": "x y"}).status_code == 422
    assert client.delete(f"{base}/versions", params={"key": "docs/a.pdf", "version_id": "../x"}).status_code == 422
    assert client.get(f"{base}/download-url", params={"key": "a", "version_id": "a&b"}).status_code == 422
    assert client.post(f"{base}/undelete", json={"key": "docs/"}).status_code == 422
    assert client.get("/apps/shop/buckets/other-files/versions", params={"key": "a"}).status_code == 404


def test_regenerate_credentials(client, fake_s3, monkeypatch):
    """접속 정보 다시 만들기: 새 키 발급 → 소유자 비밀번호 변경 → 이전 키 회수 → 장부 교체"""
    keys = iter([("AKOLD", "S1"), ("AKNEW", "S2"), ("AKX", "S3")])
    monkeypatch.setattr(apps_router.s3_admin, "issue_bucket_key",
                        lambda buckets, name, perm: (client.calls.append(("key.issue", tuple(buckets), name)) or next(keys)))
    pw_set = []

    async def set_pw(user, pw):
        pw_set.append((user, pw))

    monkeypatch.setattr(apps_router.pg_admin, "set_password", set_pw)
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres", "buckets": [
        {"suffix": "files", "access": "private"}, {"suffix": "public", "access": "public"}]})
    old = r.json()["credentials"]["env"]

    r = client.post("/apps/shop/credentials")
    assert r.status_code == 200, r.text
    env = r.json()["env"]
    assert set(env) == set(old)  # 등록 직후와 같은 형식
    assert env["S3_ACCESS_KEY_ID"] == "AKNEW" and env["S3_SECRET_ACCESS_KEY"] == "S2"
    assert env["DATABASE_URL"] != old["DATABASE_URL"] and pw_set and pw_set[0][0] == "shop"
    assert pw_set[0][1] in env["DATABASE_URL"]
    assert ("key.revoke", "AKOLD") in client.calls
    assert ("key.issue", ("shop-files", "shop-public"), "shop-app") in client.calls
    assert [k["access_key_id"] for k in client.get("/apps/shop").json()["access_keys"]] == ["AKNEW"]
    log = client.get("/audit").json()[0]
    assert log["action"] == "app.credentials" and log["ok"] and log["detail"]["revoked"] == ["AKOLD"]
    assert "S2" not in str(log) and pw_set[0][1] not in str(log)  # 시크릿·비밀번호는 감사 로그에 없음

    # 비밀번호 변경 실패 → 새 키 회수, 이전 값 그대로
    async def boom(user, pw):
        raise RuntimeError("pg down")

    monkeypatch.setattr(apps_router.pg_admin, "set_password", boom)
    r = client.post("/apps/shop/credentials")
    assert r.status_code == 500
    assert ("key.revoke", "AKX") in client.calls and ("key.revoke", "AKNEW") not in client.calls
    assert [k["access_key_id"] for k in client.get("/apps/shop").json()["access_keys"]] == ["AKNEW"]
    assert client.post("/apps/nope/credentials").status_code == 404


def test_regenerate_credentials_old_key_revoke_fails(client, fake_s3, monkeypatch):
    """비밀번호가 바뀐 뒤 이전 키 회수가 실패해도 새 접속 정보는 돌려주고 알린다"""
    keys = iter([("AKOLD", "S1"), ("AKNEW", "S2")])
    monkeypatch.setattr(apps_router.s3_admin, "issue_bucket_key", lambda buckets, name, perm: next(keys))

    def revoke(ak, missing_ok=False):
        if ak == "AKOLD":
            raise RuntimeError("rustfs down")

    monkeypatch.setattr(apps_router.s3_admin, "revoke_key", revoke)
    client.post("/apps", json={"name": "shop", "db_engine": None, "buckets": [{"suffix": "files", "access": "private"}]})
    r = client.post("/apps/shop/credentials")
    assert r.status_code == 200
    assert r.json()["env"]["S3_ACCESS_KEY_ID"] == "AKNEW"
    assert any("AKOLD" in n for n in r.json()["notes"])
    assert sorted(k["access_key_id"] for k in client.get("/apps/shop").json()["access_keys"]) == ["AKNEW", "AKOLD"]
    # 버킷·DB 가 없는 앱은 다시 만들 게 없다
    client.post("/apps", json={"name": "empty", "db_engine": None, "buckets": []})
    assert client.post("/apps/empty/credentials").status_code == 400
