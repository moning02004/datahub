"""설정 화면: 버저닝 버킷의 이전 버전 보관 일수 (재시작 없이 적용, 저장하면 버저닝 버킷 전부에 규칙 다시 적용)."""

from app.config import get_settings
from app.routers import apps as apps_router
from tests.test_apps import client, fake_s3  # noqa: F401 — 픽스처


def _enable_calls(monkeypatch, fail=()):
    calls = []

    def enable(b, d):
        if b in fail:
            raise RuntimeError("rustfs down")
        calls.append((b, d))

    monkeypatch.setattr(apps_router.s3_admin, "enable_versioning", enable)
    return calls


def test_default_comes_from_env(client):  # noqa: F811
    s = client.get("/settings").json()
    env = get_settings().bucket_version_days
    assert s == {"bucket_version_days": env, "bucket_version_days_env": env, "versioned_buckets": 0}


def test_save_applies_to_versioned_buckets_without_restart(client, fake_s3, monkeypatch):  # noqa: F811
    calls = _enable_calls(monkeypatch)
    client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False,
                               "buckets": [{"suffix": "files", "versioning": True},
                                           {"suffix": "public", "access": "public"}]})
    r = client.put("/settings", json={"bucket_version_days": 7}, headers={"x-console-op": "op-settings-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] == ["shop-files"] and body["failed"] == []
    assert body["settings"]["bucket_version_days"] == 7 and body["settings"]["versioned_buckets"] == 1
    assert calls[-1] == ("shop-files", 7)  # 버저닝 없는 버킷엔 안 건드림
    # 바로 적용: 버킷 목록·새 버킷·다시 적용 모두 새 값
    b = next(b for b in client.get("/apps/shop").json()["buckets"] if b["name"] == "shop-files")
    assert b["version_days"] == 7
    client.post("/apps/shop/buckets", json={"suffix": "logs", "versioning": True})
    assert fake_s3.get("versioned") and "shop-logs" in fake_s3["versioned"]
    client.put("/apps/shop/buckets/shop-files/versioning")
    assert calls[-1] == ("shop-files", 7)
    # 진행 단계·감사 로그
    steps = [s["label"] for s in client.get("/ops/op-settings-1").json()["steps"]]
    assert steps == ["설정 저장 (commit)", "shop-files 보관 규칙 7일로"]
    actions = {a["action"]: a for a in client.get("/audit").json()}
    assert actions["settings.update"]["detail"]["new"] == 7
    assert actions["bucket.version_rules"]["ok"] is True


def test_zero_keeps_forever_and_failures_are_reported(client, fake_s3, monkeypatch):  # noqa: F811
    client.post("/apps", json={"name": "shop", "db_engine": None, "issue_bucket_key": False,
                               "buckets": [{"suffix": "files", "versioning": True}, {"suffix": "logs", "versioning": True}]})
    calls = _enable_calls(monkeypatch, fail={"shop-logs"})
    r = client.put("/settings", json={"bucket_version_days": 0}, headers={"x-console-op": "op-settings-2"})
    assert r.status_code == 200
    assert r.json()["applied"] == ["shop-files"] and r.json()["failed"] == ["shop-logs"]
    assert calls == [("shop-files", 0)]
    assert client.get("/settings").json()["bucket_version_days"] == 0  # 일부 실패해도 설정은 저장
    a = next(a for a in client.get("/audit").json() if a["action"] == "bucket.version_rules")
    assert a["ok"] is False and "shop-logs" in a["detail"]["errors"]
    labels = [s["label"] for s in client.get("/ops/op-settings-2").json()["steps"]]
    assert "shop-files 보관 규칙 지우기 (계속 보관)" in labels


def test_range_validated(client):  # noqa: F811
    assert client.put("/settings", json={"bucket_version_days": -1}).status_code == 422
    assert client.put("/settings", json={"bucket_version_days": 3651}).status_code == 422


def test_system_info_and_security(client, monkeypatch):  # noqa: F811
    from app.routers import settings as settings_router

    s = get_settings()
    monkeypatch.setattr(s, "app_version", "v20261205-7")
    monkeypatch.setattr(s, "public_host", "192.168.0.104")

    async def checks():
        return ["Postgres 슈퍼유저가 모든 주소에서 접속 가능 (pg_hba)"]

    monkeypatch.setattr(settings_router.security, "checks", checks)
    r = client.get("/settings/system").json()
    assert r["version"] == "v20261205-7" and r["public_host"] == "192.168.0.104"
    assert r["security"] == ["Postgres 슈퍼유저가 모든 주소에서 접속 가능 (pg_hba)"]
    # 관리자 자격은 내려보내지 않는다
    monkeypatch.setattr(s, "pg_superpass", "pg-secret-123")
    monkeypatch.setattr(s, "rustfs_root_password", "s3-secret-456")
    body = client.get("/settings/system").text
    assert "pg-secret-123" not in body and "s3-secret-456" not in body


def test_system_info_security_timeout_is_null(client, monkeypatch):  # noqa: F811
    import asyncio

    from app.routers import settings as settings_router

    async def slow():
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(settings_router.security, "checks", slow)
    monkeypatch.setattr(get_settings(), "external_timeout", 0.1)
    assert client.get("/settings/system").json()["security"] is None  # 점검 못 함 ≠ 고칠 것 없음


def test_addresses_apply_immediately(client, fake_s3, monkeypatch):  # noqa: F811
    from app.services import app_settings

    monkeypatch.setattr(app_settings, "_cache", {})
    s = get_settings()
    a = client.get("/settings/addresses").json()
    assert a["s3_public_endpoint"] == "" and a["default_db_host"] == s.public_host
    assert client.put("/settings/addresses", json={"s3_public_endpoint": "fs-api.example.com"}).status_code == 422
    assert client.put("/settings/addresses", json={"db_host": "bad host!"}).status_code == 422
    r = client.put("/settings/addresses", json={"s3_public_endpoint": "https://fs-api.example.com/",
                                                "rustfs_console_url": "https://fs.example.com", "db_host": "db.example.com",
                                                "db_port_postgres": "15432"})
    assert r.status_code == 200 and r.json()["s3_public_endpoint"] == "https://fs-api.example.com"
    # 바로 적용: 새 앱 접속 정보·시스템 정보
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False, d=0: None)

    async def create_pg(db, user, pw):
        return None

    monkeypatch.setattr(apps_router.pg_admin, "create_app_db", create_pg)
    env = client.post("/apps", json={"name": "web", "db_engine": "postgres"}).json()["credentials"]["env"]
    assert env["S3_ENDPOINT"] == "https://fs-api.example.com"
    assert "@db.example.com:15432/" in env["DATABASE_URL"]
    assert client.put("/settings/addresses", json={"db_port_mysql": "70000"}).status_code == 422
    info = client.get("/settings/system").json()
    assert info["public_host"] == "db.example.com" and info["rustfs_console"] == "https://fs.example.com"
    # 빈 값 = .env 기본값으로
    client.put("/settings/addresses", json={})
    assert get_settings().s3_public_url == (s.s3_public_endpoint or f"http://{s.public_host}:9000").rstrip("/")
    assert any(x["action"] == "settings.addresses" for x in client.get("/audit").json())
