"""앱 삭제: 키 → 버킷(비우고) → DB → 계정 순서, 일부 실패 시 남은 것만 장부에 남기고 다시 시도."""

from app.routers import apps as apps_router
from tests.test_apps import client, fake_s3  # noqa: F401 — 픽스처


def _fakes(monkeypatch, calls, fail=()):
    async def drop_db(db):
        if f"db:{db}" in fail:
            raise RuntimeError("pg down")
        calls.append(("drop_db", db))

    async def drop_login(user):
        calls.append(("drop_login", user))

    def empty(b):
        if f"bucket:{b}" in fail:
            raise RuntimeError("rustfs down")
        calls.append(("empty_bucket", b))
        return 3

    monkeypatch.setattr(apps_router.pg_admin, "drop_database", drop_db)
    monkeypatch.setattr(apps_router.pg_admin, "drop_login", drop_login)
    monkeypatch.setattr(apps_router.s3_admin, "empty_and_delete_bucket", empty)


def _create(client):  # noqa: F811
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres",
                                   "buckets": [{"suffix": "files"}, {"suffix": "public", "access": "public"}]})
    assert r.status_code == 201, r.text


def test_delete_app_removes_everything(client, fake_s3, monkeypatch):  # noqa: F811
    _create(client)
    calls = []
    _fakes(monkeypatch, calls)
    client.calls.clear()
    r = client.request("DELETE", "/apps/shop", headers={"x-console-op": "op-delete-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["app_deleted"] is True and body["failed"] == []
    assert body["deleted"] == ["액세스 키 AKTEST", "버킷 shop-files", "버킷 shop-public", "데이터베이스 shop", "DB 계정 shop"]
    assert client.calls == [("key.revoke", "AKTEST")]  # 키를 먼저 (비우는 동안 앱이 못 올리게)
    assert calls == [("empty_bucket", "shop-files"), ("empty_bucket", "shop-public"), ("drop_db", "shop"), ("drop_login", "shop")]
    assert client.get("/apps/shop").status_code == 404
    assert client.get("/apps").json() == []
    steps = [s["label"] for s in client.get("/ops/op-delete-1").json()["steps"]]
    assert steps[0].startswith("차례 기다리기") and steps[-1] == "장부에서 지우기 (commit)"
    log = next(a for a in client.get("/audit").json() if a["action"] == "app.delete")
    assert log["ok"] is True and log["detail"]["app_deleted"] is True
    # 같은 이름으로 다시 만들 수 있다
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False, d=0: None)
    assert client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False}).status_code == 201


def test_partial_failure_keeps_app_and_retry_finishes(client, fake_s3, monkeypatch):  # noqa: F811
    _create(client)
    calls = []
    _fakes(monkeypatch, calls, fail={"bucket:shop-public", "db:shop"})
    r = client.request("DELETE", "/apps/shop")
    assert r.status_code == 200
    body = r.json()
    assert body["app_deleted"] is False
    assert body["failed"] == ["버킷 shop-public", "데이터베이스 shop"]
    assert "버킷 shop-files" in body["deleted"] and "DB 계정 shop" in body["deleted"]  # 나머지는 계속
    left = client.get("/apps/shop").json()
    assert [b["name"] for b in left["buckets"]] == ["shop-public"]
    assert [d["name"] for d in left["databases"]] == ["shop"] and left["access_keys"] == [] and left["db_users"] == []
    log = next(a for a in client.get("/audit").json() if a["action"] == "app.delete")
    assert log["ok"] is False and "rustfs down" in log["detail"]["errors"]["버킷 shop-public"]

    # 다시 삭제: 남은 것만 시도
    calls.clear()
    _fakes(monkeypatch, calls)
    r = client.request("DELETE", "/apps/shop")
    assert r.json()["app_deleted"] is True and r.json()["deleted"] == ["버킷 shop-public", "데이터베이스 shop"]
    assert calls == [("empty_bucket", "shop-public"), ("drop_db", "shop")]
    assert client.get("/apps/shop").status_code == 404


def test_delete_unknown_app(client):  # noqa: F811
    assert client.request("DELETE", "/apps/nope").status_code == 404
