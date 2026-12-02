"""DB 여러 개 + 계정별 DB 권한, 액세스 키. 외부 서비스는 가짜."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as dbmod
from app.main import app
from app.models import App, Bucket, Database, DbGrant, DbUser
from app.services import mysql_admin, pg_admin, s3_admin


@pytest.fixture
def client(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def init():
        async with engine.begin() as c:
            await c.run_sync(dbmod.Base.metadata.create_all)
        async with Session() as s:
            blog = App(name="blog", db_engine="postgres")
            d = Database(name="blog")
            blog.databases.append(d)
            owner = DbUser(username="blog", role="owner")
            owner.grants.append(DbGrant(database=d, role="owner"))
            blog.db_users.append(owner)
            blog.buckets += [Bucket(name="blog-files", access="private"), Bucket(name="blog-public", access="public")]
            ghost = App(name="ghost", db_engine="mysql")
            gd = Database(name="ghost")
            ghost.databases.append(gd)
            gowner = DbUser(username="ghost", host_pattern="10.0.0.%", role="owner")
            gowner.grants.append(DbGrant(database=gd, role="owner"))
            ghost.db_users.append(gowner)
            s.add_all([blog, ghost, App(name="cdn")])
            await s.commit()

    asyncio.run(init())

    async def session_override():
        async with Session() as s:
            yield s

    async def noop(*a, **k):
        return None

    monkeypatch.setattr("app.main.init_db", noop)
    monkeypatch.setattr("app.main.ensure_console_database", noop)
    app.dependency_overrides[dbmod.get_session] = session_override

    calls = []

    def rec(name):
        async def f(*a):
            calls.append((name, *a))
        return f

    for mod, fns in ((pg_admin, ("create_owned_database", "create_login", "drop_login", "grant", "revoke", "purge", "set_password", "drop_database")),
                     (mysql_admin, ("create_owned_database", "create_login", "drop_login", "grant", "revoke", "set_password", "drop_database"))):
        for fn in fns:
            monkeypatch.setattr(mod, fn, rec(f"{mod.__name__.rsplit('.', 1)[-1].split('_')[0]}.{fn}"))
    monkeypatch.setattr(s3_admin, "issue_bucket_key",
                        lambda b, n, p: (calls.append(("issue", tuple(b), n, p)) or (f"AK{len(calls)}", "SECRET")))
    monkeypatch.setattr(s3_admin, "revoke_key", lambda ak: calls.append(("revoke", ak)))
    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
        c.calls = calls
        yield c
    app.dependency_overrides.clear()


def names(calls, prefix):
    return [c for c in calls if c[0].startswith(prefix)]


def test_add_database_uses_app_engine_and_owner(client):
    r = client.post("/apps/blog/databases", json={"suffix": "analytics"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "blog_analytics"
    assert client.calls[-1] == ("pg.create_owned_database", "blog_analytics", "blog")
    assert client.post("/apps/blog/databases", json={"suffix": "analytics"}).status_code == 409
    d = client.get("/apps/blog").json()
    assert [x["name"] for x in d["databases"]] == ["blog", "blog_analytics"]
    assert d["db_users"][0]["grants"] == [{"database": "blog", "role": "owner"}, {"database": "blog_analytics", "role": "owner"}]
    # MySQL 앱은 MySQL 로 (엔진을 고르는 입력이 없다)
    client.post("/apps/ghost/databases", json={"suffix": "stats"})
    assert client.calls[-1] == ("mysql.create_owned_database", "ghost_stats", "ghost", "10.0.0.%")
    assert client.post("/apps/cdn/databases", json={"suffix": "x"}).status_code == 400


def test_user_with_per_database_grants(client):
    client.post("/apps/blog/databases", json={"suffix": "analytics"})
    client.calls.clear()
    r = client.post("/apps/blog/db-users", json={"suffix": "bi", "grants": [
        {"database": "blog", "role": "readonly"}, {"database": "blog_analytics", "role": "full"}]})
    assert r.status_code == 201, r.text
    env = r.json()["env"]
    assert env["DATABASE_URL"].endswith("/blog") and env["DATABASE_URL_ANALYTICS"].endswith("/blog_analytics")
    assert names(client.calls, "pg.grant") == [("pg.grant", "blog", "blog", "blog_bi", "readonly"),
                                               ("pg.grant", "blog_analytics", "blog", "blog_bi", "full")]
    u = next(u for u in client.get("/apps/blog").json()["db_users"] if u["username"] == "blog_bi")
    assert u["role"] == "user" and u["grants"] == [{"database": "blog", "role": "readonly"}, {"database": "blog_analytics", "role": "full"}]

    # 권한 변경: blog 회수, analytics 는 읽기 전용으로
    client.calls.clear()
    r = client.put("/apps/blog/db-users/blog_bi/grants", json={"grants": [{"database": "blog_analytics", "role": "readonly"}]})
    assert r.status_code == 204, r.text
    assert client.calls == [("pg.revoke", "blog", "blog", "blog_bi"), ("pg.grant", "blog_analytics", "blog", "blog_bi", "readonly")]
    u = next(u for u in client.get("/apps/blog").json()["db_users"] if u["username"] == "blog_bi")
    assert u["grants"] == [{"database": "blog_analytics", "role": "readonly"}]

    # 비밀번호 재발급은 권한 있는 DB 접속 정보만
    env = client.post("/apps/blog/db-users/blog_bi/reset-password").json()["env"]
    assert list(env) == ["DATABASE_URL"] and env["DATABASE_URL"].endswith("/blog_analytics")

    # 삭제: 앱의 모든 DB 에서 정리 후 로그인 삭제
    client.calls.clear()
    assert client.delete("/apps/blog/db-users/blog_bi").status_code == 204
    assert client.calls == [("pg.purge", "blog", "blog", "blog_bi"), ("pg.purge", "blog_analytics", "blog", "blog_bi"),
                            ("pg.drop_login", "blog_bi")]
    actions = [a["action"] for a in client.get("/audit").json()][:4]
    assert actions == ["dbuser.delete", "dbuser.reset_password", "dbuser.grants", "dbuser.create"]


def test_grant_rules(client):
    assert client.post("/apps/blog/db-users", json={"suffix": "x", "grants": []}).status_code == 422  # 최소 1개
    assert client.post("/apps/blog/db-users", json={"suffix": "x", "grants": [{"database": "ghost", "role": "readonly"}]}).status_code == 400
    assert client.post("/apps/blog/db-users", json={"suffix": "x", "grants": [{"database": "blog", "role": "owner"}]}).status_code == 422
    dup = [{"database": "blog", "role": "readonly"}, {"database": "blog", "role": "full"}]
    assert client.post("/apps/blog/db-users", json={"suffix": "x", "grants": dup}).status_code == 422
    assert client.put("/apps/blog/db-users/blog/grants", json={"grants": []}).status_code == 400  # 소유자
    assert client.delete("/apps/blog/db-users/blog").status_code == 400
    assert client.calls == []


def test_failed_grant_rolls_back_login(client, monkeypatch):
    async def boom(*a):
        raise RuntimeError("permission denied")

    monkeypatch.setattr(pg_admin, "grant", boom)
    r = client.post("/apps/blog/db-users", json={"suffix": "x", "grants": [{"database": "blog", "role": "readonly"}]})
    assert r.status_code == 500
    assert ("pg.drop_login", "blog_x") in client.calls
    assert all(u["username"] != "blog_x" for u in client.get("/apps/blog").json()["db_users"])


def test_mysql_user(client):
    r = client.post("/apps/ghost/db-users", json={"suffix": "ro", "grants": [{"database": "ghost", "role": "readonly"}]})
    assert r.status_code == 201 and r.json()["env"]["DB_USER"] == "ghost_ro" and r.json()["env"]["DB_NAME"] == "ghost"
    assert client.calls[:2] == [("mysql.create_login", "ghost_ro", client.calls[0][2], "10.0.0.%"),
                                ("mysql.grant", "ghost", "ghost_ro", "10.0.0.%", "readonly")]
    r = client.post("/apps/ghost/db-users/ghost/reset-password")
    assert r.status_code == 200 and client.calls[-1][:3] == ("mysql.set_password", "ghost", "10.0.0.%")


def test_key_issue_and_revoke(client):
    r = client.post("/apps/blog/keys", json={"label": "cdn", "permission": "ro", "buckets": ["blog-public"]})
    assert r.status_code == 201, r.text
    k = r.json()
    assert k["name"] == "blog-cdn" and k["buckets"] == ["blog-public"] and k["env"]["S3_SECRET_ACCESS_KEY"] == "SECRET"
    assert client.calls[-1] == ("issue", ("blog-public",), "blog-cdn", "ro")
    client.post("/apps/blog/keys", json={"label": "app"})  # 기본: 앱 버킷 전체, rw
    assert client.calls[-1] == ("issue", ("blog-files", "blog-public"), "blog-app", "rw")
    assert client.post("/apps/blog/keys", json={"label": "x", "buckets": ["other-files"]}).status_code == 400
    assert client.post("/apps/cdn/keys", json={"label": "x"}).status_code == 400
    assert client.post("/apps/blog/keys", json={"label": "cdn"}).status_code == 409
    listed = client.get("/keys").json()
    assert {x["name"] for x in listed} == {"blog-cdn", "blog-app"} and listed[0]["app"] == "blog"
    assert client.delete(f"/apps/blog/keys/{k['access_key_id']}").status_code == 204
    assert ("revoke", k["access_key_id"]) in client.calls
    assert client.delete(f"/apps/ghost/keys/{k['access_key_id']}").status_code == 404


def test_key_policy_is_object_scoped():
    p = s3_admin.key_policy(["blog-files"], "rw")
    actions = set(p["Statement"][0]["Action"])
    assert "s3:*" not in actions and not any("Policy" in a or a == "s3:DeleteBucket" for a in actions)
    assert p["Statement"][0]["Resource"] == ["arn:aws:s3:::blog-files", "arn:aws:s3:::blog-files/*"]
    assert "s3:PutObject" not in s3_admin.key_policy(["b"], "ro")["Statement"][0]["Action"]
    assert "s3:GetObject" not in s3_admin.key_policy(["b"], "wo")["Statement"][0]["Action"]
    json.dumps(p)
    with pytest.raises(ValueError):
        s3_admin.key_policy([], "rw")


def test_revoke_failure_is_audited(client, monkeypatch):
    k = client.post("/apps/blog/keys", json={"label": "x"}).json()

    def boom(ak):
        raise RuntimeError("admin api down")

    monkeypatch.setattr(s3_admin, "revoke_key", boom)
    assert client.delete(f"/apps/blog/keys/{k['access_key_id']}").status_code == 500
    log = client.get("/audit").json()[0]
    assert log["action"] == "key.revoke" and log["ok"] is False and log["target"] == "blog-x"
