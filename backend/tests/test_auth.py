import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import auth
from app import db as dbmod
from app.config import Settings
from app.main import app
from app.services import accounts

pytestmark = pytest.mark.no_login

ENV_PW = "first-password-123"


@pytest.fixture
def settings():
    return Settings(admin_username="admin", admin_password=ENV_PW, session_secret="k" * 32)


@pytest.fixture
def client(monkeypatch, tmp_path, settings):
    for mod in ("app.auth", "app.services.accounts"):
        monkeypatch.setattr(f"{mod}.get_settings", lambda: settings)
    monkeypatch.setattr("app.routers.auth.get_settings", lambda: settings)
    monkeypatch.setattr(accounts, "_N", 2**10)  # 테스트는 빠르게
    auth._secret.cache_clear()
    auth.throttle.reset()

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def init():
        async with engine.begin() as c:
            await c.run_sync(dbmod.Base.metadata.create_all)

    asyncio.run(init())

    async def session_override():
        async with Session() as s:
            yield s

    async def noop():
        return None

    monkeypatch.setattr("app.main.init_db", noop)
    monkeypatch.setattr("app.main.ensure_console_database", noop)
    app.dependency_overrides[dbmod.get_session] = session_override
    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
        yield c
    app.dependency_overrides.clear()
    auth._secret.cache_clear()


def login(c, user="admin", pw=ENV_PW):
    return c.post("/auth/login", json={"username": user, "password": pw})


def test_protected_without_login(client):
    assert client.get("/apps").status_code == 401
    assert client.get("/health").status_code == 200
    # 예전처럼 헤더만으로는 통과하지 못한다
    assert client.get("/apps", headers={"X-Forwarded-User": "admin"}).status_code == 401


def test_login_flow_creates_first_account_from_env(client):
    assert login(client, pw="nope").status_code == 401
    r = login(client)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "console_session=" in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert client.get("/auth/me").json() == {"username": "admin", "name": None, "role": "owner"}
    users = client.get("/users").json()
    assert [u["username"] for u in users] == ["admin"] and users[0]["me"] is True
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_throttle(client):
    for _ in range(5):
        login(client, pw="x")
    assert login(client).status_code == 429


def test_token_tamper_and_expiry(client):
    t = auth.make_token("admin", "v1")
    assert auth.verify_token(t) == ("admin", "v1")
    payload, sig = t.split(".")
    assert auth.verify_token(payload + "." + "0" * len(sig)) is None
    assert auth.verify_token(t, now=time.time() + 13 * 3600) is None  # 12시간 만료
    # 서명이 맞아도 계정이 없거나 지문이 다르면 통과 못 함
    login(client)
    client.cookies.set("console_session", auth.make_token("someone-else"))
    assert client.get("/auth/me").status_code == 401
    client.cookies.set("console_session", auth.make_token("admin", "wrong"))
    assert client.get("/auth/me").status_code == 401


def test_change_password_and_other_sessions_end(client):
    login(client)
    old_cookie = client.cookies.get("console_session")
    assert client.put("/users/me/password", json={"current": "nope", "new": "x" * 12}).status_code == 403
    assert client.put("/users/me/password", json={"current": ENV_PW, "new": "short"}).status_code == 422
    r = client.put("/users/me/password", json={"current": ENV_PW, "new": "brand-new-pass-1"})
    assert r.status_code == 204
    assert client.get("/auth/me").status_code == 200  # 지금 세션은 새 쿠키로 이어진다
    other = TestClient(app, headers={"X-Console-Request": "1"})
    other.cookies.set("console_session", old_cookie)
    assert other.get("/auth/me").status_code == 401  # 예전 세션은 끊김
    client.post("/auth/logout")
    assert login(client).status_code == 401  # .env 비밀번호는 더 이상 안 됨
    assert login(client, pw="brand-new-pass-1").status_code == 200


def test_password_reset_flag(client, settings):
    login(client)
    client.put("/users/me/password", json={"current": ENV_PW, "new": "forgotten-pass-9"})
    client.post("/auth/logout")
    assert login(client).status_code == 401
    settings.admin_password_reset = True
    assert login(client).status_code == 200  # 복구: .env 비밀번호로 되돌아감
    settings.admin_password_reset = False
    client.post("/auth/logout")
    assert login(client).status_code == 200 and login(client, pw="forgotten-pass-9").status_code == 401


def test_add_and_delete_users(client):
    login(client)
    assert client.post("/users", json={"username": "Bad Name", "password": "x" * 12}).status_code == 422
    assert client.post("/users", json={"username": "kim", "password": "short"}).status_code == 422
    r = client.post("/users", json={"username": "kim", "password": "kim-password-12", "role": "owner", "name": "김철수"})
    assert r.status_code == 201 and r.json()["me"] is False and r.json()["name"] == "김철수"
    assert client.post("/users", json={"username": "kim", "password": "kim-password-12"}).status_code == 409
    assert client.delete("/users/admin").status_code == 409  # 지금 로그인한 계정
    # kim 으로 로그인해서 admin 을 지우면 admin 세션은 끊긴다
    admin_cookie = client.cookies.get("console_session")
    client.post("/auth/logout")
    assert login(client, "kim", "kim-password-12").status_code == 200
    assert client.delete("/users/admin").status_code == 204
    assert client.delete("/users/kim").status_code == 409  # 자기 자신 (마지막이기도 함)
    other = TestClient(app, headers={"X-Console-Request": "1"})
    other.cookies.set("console_session", admin_cookie)
    assert other.get("/auth/me").status_code == 401
    # 계정이 있으면 .env 비밀번호로 첫 계정을 다시 만들지 않는다
    client.post("/auth/logout")
    assert login(client).status_code == 401


def test_password_hash_roundtrip():
    h = accounts.hash_password("correct horse battery")
    assert h.startswith("scrypt$") and "correct" not in h
    assert accounts.verify_password("correct horse battery", h)
    assert not accounts.verify_password("wrong", h) and not accounts.verify_password("x", "garbage")


def test_mutations_require_console_header(client):
    with TestClient(app) as bare:  # 헤더 없는 클라이언트 (다른 사이트에서 온 폼 전송 흉내)
        r = bare.post("/auth/login", json={"username": "admin", "password": ENV_PW})
        assert r.status_code == 403 and "X-Console-Request" in r.json()["detail"]
        assert bare.post("/apps/x/restore", content=b"SELECT 1", headers={"content-type": "text/plain"}).status_code == 403
        assert bare.get("/health").status_code == 200  # 조회는 그대로


def test_roles(client):
    login(client)
    me = client.get("/auth/me").json()
    assert me["role"] == "owner"  # 첫 계정은 최고관리자
    assert client.get("/users").json()[0]["last_login_at"]
    client.post("/users", json={"username": "lee", "password": "lee-password-12", "role": "admin"})
    client.post("/users", json={"username": "park", "password": "park-password-12", "role": "viewer"})
    # 마지막 최고관리자는 역할을 낮추거나 지울 수 없다
    assert client.put("/users/admin/role", json={"role": "admin"}).status_code == 409
    assert client.put("/users/lee/role", json={"role": "superman"}).status_code == 422
    assert client.put("/users/lee/name", json={"name": "이영희"}).json()["name"] == "이영희"
    assert client.put("/users/me/name", json={"name": "관리자"}).json()["name"] == "관리자"
    assert client.get("/auth/me").json()["name"] == "관리자"
    # 다른 계정 비밀번호 재설정 → 그 계정 세션 끊김
    client.post("/auth/logout")
    login(client, "lee", "lee-password-12")
    lee_cookie = client.cookies.get("console_session")
    # 중간관리자: 리소스는 바꿀 수 있지만 계정·설정은 못 바꾼다 (자기 것은 가능)
    assert client.post("/users", json={"username": "x1", "password": "x1-password-123"}).status_code == 403
    assert client.put("/settings/addresses", json={}).status_code == 403
    assert client.put("/users/me/name", json={"name": "영희"}).status_code == 200
    assert client.post("/apps/x/credentials").status_code == 403  # 접속 정보 다시 만들기는 최고관리자만
    assert client.get("/users").status_code == 200
    client.post("/auth/logout")
    login(client)
    assert client.put("/users/lee/password", json={"new": "lee-new-password-1"}).status_code == 204
    assert client.put("/users/admin/password", json={"new": "admin-new-password"}).status_code == 409
    other = TestClient(app, headers={"X-Console-Request": "1"})
    other.cookies.set("console_session", lee_cookie)
    assert other.get("/auth/me").status_code == 401
    # 보기 전용: 모든 변경 거부, 조회는 가능
    client.post("/auth/logout")
    login(client, "park", "park-password-12")
    assert client.get("/users").status_code == 200
    assert client.post("/apps", json={"name": "zz"}).status_code == 403
    assert client.put("/users/me/name", json={"name": "박"}).status_code == 403
    # 역할 승격 후 마지막 owner 제한 풀림
    client.post("/auth/logout")
    login(client)
    assert client.put("/users/lee/role", json={"role": "owner"}).json()["role"] == "owner"
    assert client.put("/users/admin/role", json={"role": "viewer"}).status_code == 200


def test_totp_codes():
    from app.services import totp
    s = totp.new_secret()
    now = 1_800_000_000
    code = totp.code_at(s, int(now // 30))
    step = totp.verify(s, code, now=now)
    assert step == int(now // 30)
    assert totp.verify(s, code, last_step=step, now=now) is None  # 같은 코드 두 번은 안 됨
    assert totp.verify(s, totp.code_at(s, step - 1), now=now) is not None  # 시계 오차 ±30초
    assert totp.verify(s, totp.code_at(s, step - 3), now=now) is None
    assert totp.verify(s, "12345", now=now) is None
    # RFC 6238 부록 B 테스트 벡터 (SHA1, 8자리 → 끝 6자리)
    import base64
    rfc = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(rfc, 59 // 30) == "287082"
    codes, stored = totp.new_recovery_codes()
    rest = totp.use_recovery_code(stored, codes[0].upper())
    assert rest and totp.recovery_left(rest) == 9
    assert totp.use_recovery_code(rest, codes[0]) is None  # 한 번만
    svg = totp.qr_svg(totp.uri(s, "a-long-username.for-qr"))
    assert svg.startswith("<svg viewBox=") and "width=" not in svg.split(">")[0]  # 상자에 맞춰 줄어들게 (잘림 방지)


def test_two_factor_login(client):
    from app.services import totp
    login(client)
    # 켜기: 비밀키(저장 안 함) → 비밀번호 + 코드 확인 → 복구 코드
    setup = client.post("/users/me/totp/setup").json()
    assert setup["uri"].startswith("otpauth://totp/") and "<svg" in setup["qr_svg"]
    secret = setup["secret"]
    now_code = lambda: totp.code_at(secret, int(time.time() // 30))  # noqa: E731
    assert client.post("/users/me/totp", json={"secret": secret, "code": now_code(), "password": "wrong-password-1"}).status_code == 403
    assert client.post("/users/me/totp", json={"secret": secret, "code": "000000", "password": ENV_PW}).status_code in (422,)
    old_cookie = client.cookies.get("console_session")
    r = client.post("/users/me/totp", json={"secret": secret, "code": now_code(), "password": ENV_PW})
    assert r.status_code == 200, r.text
    codes = r.json()["codes"]
    assert len(codes) == 10
    assert client.get("/auth/me").status_code == 200  # 지금 세션은 새 쿠키로 이어짐
    other = TestClient(app, headers={"X-Console-Request": "1"})
    other.cookies.set("console_session", old_cookie)
    assert other.get("/auth/me").status_code == 401  # 켜기 전 세션은 끊김
    me = [u for u in client.get("/users").json() if u["me"]][0]
    assert me["totp"] is True and me["recovery_left"] == 10

    # 로그인: 비밀번호만으로는 세션 없음
    client.post("/auth/logout")
    client.cookies.clear()
    r = login(client).json()
    assert r["mfa_required"] is True and r["ticket"]
    assert client.get("/auth/me").status_code == 401
    assert client.post("/auth/login/mfa", json={"ticket": r["ticket"], "code": "000000"}).status_code == 401
    assert client.post("/auth/login/mfa", json={"ticket": "x.y", "code": now_code()}).status_code == 401
    # 방금 켤 때 쓴 코드는 다시 못 쓴다 → 복구 코드로 로그인
    ok = client.post("/auth/login/mfa", json={"ticket": r["ticket"], "code": codes[0]})
    assert ok.status_code == 200, ok.text
    assert client.get("/auth/me").json()["username"] == "admin"
    assert [u for u in client.get("/users").json() if u["me"]][0]["recovery_left"] == 9
    log = client.get("/audit").json()
    assert log[0]["action"] == "auth.login" and log[0]["detail"]["mfa"] == "recovery"
    assert log[1]["ok"] is False  # 틀린 코드 기록
    # 쓴 복구 코드는 다시 못 쓴다
    client.post("/auth/logout")
    client.cookies.clear()
    t = login(client).json()["ticket"]
    assert client.post("/auth/login/mfa", json={"ticket": t, "code": codes[0]}).status_code == 401
    assert client.post("/auth/login/mfa", json={"ticket": t, "code": codes[1]}).status_code == 200

    # 복구 코드 다시 만들기 · 끄기 (현재 비밀번호 확인)
    assert client.post("/users/me/totp/recovery-codes", json={"password": "nope-nope-nope"}).status_code == 403
    assert len(client.post("/users/me/totp/recovery-codes", json={"password": ENV_PW}).json()["codes"]) == 10
    assert client.post("/users/me/totp/disable", json={"password": ENV_PW}).status_code == 204
    client.post("/auth/logout")
    client.cookies.clear()
    assert login(client).json()["mfa_required"] is False


def test_two_factor_owner_reset_and_env_recovery(client, settings):
    from app.services import totp
    login(client)
    client.post("/users", json={"username": "lee", "password": "lee-password-12", "role": "viewer"})
    client.post("/auth/logout")
    login(client, "lee", "lee-password-12")
    # 보기 전용 계정도 내 2단계 인증은 켤 수 있다
    secret = client.post("/users/me/totp/setup").json()["secret"]
    code = totp.code_at(secret, int(time.time() // 30))
    assert client.post("/users/me/totp", json={"secret": secret, "code": code, "password": "lee-password-12"}).status_code == 200
    assert client.put("/users/me/name", json={"name": "x"}).status_code == 403  # 다른 변경은 여전히 막힘
    lee_cookie = client.cookies.get("console_session")
    client.post("/auth/logout")
    login(client)
    # 설정 > 보안 점검: 2단계 인증 없는 최고관리자
    assert any("admin" in w and "2단계" in w for w in client.get("/settings/system").json()["security"] or [])
    # 최고관리자가 다른 계정의 2단계 인증을 끈다 → 그 계정 세션 끊김
    assert client.delete("/users/admin/totp").status_code == 409
    assert client.delete("/users/lee/totp").status_code == 204
    other = TestClient(app, headers={"X-Console-Request": "1"})
    other.cookies.set("console_session", lee_cookie)
    assert other.get("/auth/me").status_code == 401
    # ADMIN_PASSWORD_RESET 복구는 2단계 인증도 끈다 (휴대폰을 잃은 최고관리자)
    s2 = client.post("/users/me/totp/setup").json()["secret"]
    client.post("/users/me/totp", json={"secret": s2, "code": totp.code_at(s2, int(time.time() // 30)), "password": ENV_PW})
    client.post("/auth/logout")
    client.cookies.clear()
    assert login(client).json()["mfa_required"] is True
    settings.admin_password_reset = True
    assert login(client).json()["mfa_required"] is False
