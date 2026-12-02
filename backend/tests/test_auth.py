import time

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.config import Settings
from app.main import app

pytestmark = pytest.mark.no_login


@pytest.fixture
def client(monkeypatch):
    s = Settings(admin_username="admin", admin_password="pw-123", session_secret="k" * 32)
    monkeypatch.setattr("app.auth.get_settings", lambda: s)
    monkeypatch.setattr("app.routers.auth.get_settings", lambda: s)
    auth._secret.cache_clear()
    auth.throttle.reset()

    async def noop():
        return None

    async def no_audit(*a, **k):
        return None

    monkeypatch.setattr("app.main.init_db", noop)
    monkeypatch.setattr("app.main.ensure_console_database", noop)
    monkeypatch.setattr("app.routers.auth.audit.record", no_audit)

    async def no_session():
        yield None

    from app.db import get_session
    app.dependency_overrides[get_session] = no_session
    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
        yield c
    app.dependency_overrides.clear()
    auth._secret.cache_clear()


def test_protected_without_login(client):
    assert client.get("/apps").status_code == 401
    assert client.get("/health").status_code == 200
    # 예전처럼 헤더만으로는 통과하지 못한다
    assert client.get("/apps", headers={"X-Forwarded-User": "admin"}).status_code == 401


def test_login_flow(client):
    assert client.post("/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    r = client.post("/auth/login", json={"username": "admin", "password": "pw-123"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "console_session=" in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert client.get("/auth/me").json() == {"username": "admin"}
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_throttle(client):
    for _ in range(5):
        client.post("/auth/login", json={"username": "admin", "password": "x"})
    assert client.post("/auth/login", json={"username": "admin", "password": "pw-123"}).status_code == 429


def test_token_tamper_and_expiry(client):
    t = auth.make_token("admin")
    assert auth.verify_token(t) == "admin"
    payload, sig = t.split(".")
    assert auth.verify_token(payload + "." + "0" * len(sig)) is None
    assert auth.verify_token(t, now=time.time() + 13 * 3600) is None  # 12시간 만료
    assert auth.verify_token(auth.make_token("someone-else")) is None


def test_mutations_require_console_header(client):
    from fastapi.testclient import TestClient as TC
    with TC(app) as bare:  # 헤더 없는 클라이언트 (다른 사이트에서 온 폼 전송 흉내)
        r = bare.post("/auth/login", json={"username": "admin", "password": "pw-123"})
        assert r.status_code == 403 and "X-Console-Request" in r.json()["detail"]
        assert bare.post("/apps/x/restore", content=b"SELECT 1", headers={"content-type": "text/plain"}).status_code == 403
        assert bare.get("/health").status_code == 200  # 조회는 그대로
