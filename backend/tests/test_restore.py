"""덤프 업로드 → 복원 작업 흐름. DB 서버는 가짜로 바꾸고 순서·정리·감사 로그만 검증한다."""

import asyncio
import gzip
import os
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as dbmod
from app.main import app
from app.models import App, Database, DbGrant, DbUser
from app.services import restore


@pytest.fixture
def client(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def init():
        async with engine.begin() as c:
            await c.run_sync(dbmod.Base.metadata.create_all)
        async with Session() as s:
            blog, ghost = App(name="blog", db_engine="postgres"), App(name="ghost", db_engine="mysql")
            blog.databases += [Database(name="blog"), Database(name="blog_logs")]
            ro = DbUser(username="blog_ro", role="user")
            ro.grants.append(DbGrant(database=blog.databases[0], role="readonly"))
            blog.db_users.append(ro)
            ghost.databases.append(Database(name="ghost"))
            s.add_all([blog, ghost, App(name="cdn")])
            await s.commit()

    asyncio.run(init())

    async def session_override():
        async with Session() as s:
            yield s

    async def noop():
        return None

    monkeypatch.setattr("app.main.init_db", noop)
    monkeypatch.setattr("app.main.ensure_console_database", noop)
    monkeypatch.setattr(dbmod, "SessionLocal", Session)  # 백그라운드 작업의 감사 로그
    monkeypatch.setattr("app.config.get_settings", lambda: _settings(tmp_path))
    monkeypatch.setattr("app.routers.restore.get_settings", lambda: _settings(tmp_path))
    app.dependency_overrides[dbmod.get_session] = session_override

    calls: list = []
    pg, my = restore.pg_admin, restore.mysql_admin

    def rec(name, ret=None):
        async def f(*a):
            calls.append((name, *a))
            return ret
        return f

    monkeypatch.setattr(pg, "create_database", rec("pg.create_db"))
    monkeypatch.setattr(pg, "drop_database", rec("pg.drop_db"))
    monkeypatch.setattr(pg, "create_temp_login", rec("pg.temp_login", ("console_restore_x", "pw")))
    monkeypatch.setattr(pg, "drop_temp_login", rec("pg.drop_login"))
    monkeypatch.setattr(pg, "swap_database", rec("pg.swap"))
    monkeypatch.setattr(pg, "grant", rec("pg.grant"))
    monkeypatch.setattr(my, "create_temp_user", rec("my.temp_user", ("console_restore_y", "pw")))
    monkeypatch.setattr(my, "drop_temp_user", rec("my.drop_user"))
    monkeypatch.setattr(my, "recreate_database", rec("my.recreate"))
    monkeypatch.setattr(my, "drop_database", rec("my.drop_db"))
    monkeypatch.setattr(my, "objects_defined_by", rec("my.check_definer", []))

    def fake_apply_pg(job, dbname, user, pw, owner):
        calls.append(("pg.apply", dbname, user, owner, open(job.path, "rb").read()))
        if b"FAIL" in open(job.path, "rb").read():
            raise restore.ApplyError(3, b"SELECT FAIL", RuntimeError("syntax error"))
        job.statements = 2

    def fake_apply_mysql(job, dbname, user, pw):
        calls.append(("my.apply", dbname, user))
        if b"FAIL" in open(job.path, "rb").read():
            raise restore.ApplyError(1, b"x", RuntimeError("boom"))
        job.statements = 5

    monkeypatch.setattr(restore, "_apply_pg", fake_apply_pg)
    monkeypatch.setattr(restore, "_apply_mysql", fake_apply_mysql)
    restore.JOBS.clear()
    restore._BUSY.clear()

    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
        c.calls = calls
        yield c
    app.dependency_overrides.clear()


def _settings(tmp_path):
    from app.config import Settings

    d = tmp_path / "uploads"
    d.mkdir(exist_ok=True)
    return Settings(restore_tmp_dir=str(d), restore_max_bytes=1024)


def upload(c, name, body: bytes, **params):
    return c.post(f"/apps/{name}/restore", params={"filename": "dump.sql", **params}, content=body,
                  headers={"content-type": "application/octet-stream"})


def wait(c, job_id):
    for _ in range(100):
        j = c.get(f"/restores/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_pg_append(client, tmp_path):
    r = upload(client, "blog", b"CREATE TABLE t (id int);\n")
    assert r.status_code == 202, r.text
    j = wait(client, r.json()["id"])
    assert j["status"] == "ok" and j["statements"] == 2 and j["database"] == "blog"
    names = [c[0] for c in client.calls]
    assert names == ["pg.temp_login", "pg.apply", "pg.drop_login", "pg.grant"]
    # 복원된 객체에 기존 계정 권한을 다시 적용 (임시 역할이 만든 객체엔 소유자 기본 권한이 안 붙음)
    assert client.calls[-1][1:] == ("blog", "blog", "blog_ro", "readonly")
    assert client.calls[1][1:4] == ("blog", "console_restore_x", "blog")  # 임시 역할로, 소유자 역할로 SET ROLE
    assert os.listdir(tmp_path / "uploads") == []  # 업로드 임시 파일 정리
    log = client.get("/audit").json()[0]
    assert log["action"] == "db.restore" and log["ok"] and log["detail"]["mode"] == "append"
    assert client.get("/apps/blog/restores").json()[0]["id"] == j["id"]


def test_pg_replace_swaps_only_after_success(client):
    r = upload(client, "blog", gzip.compress(b"SELECT 1;\n"), mode="replace", confirm="blog")
    j = wait(client, r.json()["id"])
    assert j["status"] == "ok"
    assert [c[0] for c in client.calls] == ["pg.create_db", "pg.temp_login", "pg.apply", "pg.drop_login", "pg.swap", "pg.grant"]
    assert client.calls[0][1:] == ("blog__restore", "blog")
    assert client.calls[-2][1:] == ("blog__restore", "blog")


def test_pg_replace_failure_keeps_original(client):
    r = upload(client, "blog", b"SELECT FAIL;\n", mode="replace", confirm="blog")
    j = wait(client, r.json()["id"])
    assert j["status"] == "failed" and "3번째 문장" in j["error"]
    names = [c[0] for c in client.calls]
    assert "pg.swap" not in names and ("pg.drop_db", "blog__restore") in client.calls
    log = client.get("/audit").json()[0]
    assert log["action"] == "db.restore" and log["ok"] is False


def test_mysql_replace_validates_in_temp_db_first(client):
    r = upload(client, "ghost", b"CREATE TABLE t (id int);\n", mode="replace", confirm="ghost")
    j = wait(client, r.json()["id"])
    assert j["status"] == "ok" and j["statements"] == 5
    assert [c[:2] for c in client.calls] == [
        ("my.recreate", "ghost__restore"), ("my.temp_user", ["ghost", "ghost__restore"]),
        ("my.apply", "ghost__restore"), ("my.recreate", "ghost"), ("my.apply", "ghost"),
        ("my.check_definer", "ghost"), ("my.drop_db", "ghost__restore"), ("my.drop_user", "console_restore_y"),
    ]


def test_mysql_replace_validation_failure_does_not_touch_db(client):
    r = upload(client, "ghost", b"FAIL;\n", mode="replace", confirm="ghost")
    j = wait(client, r.json()["id"])
    assert j["status"] == "failed"
    assert ("my.recreate", "ghost") not in client.calls
    assert ("my.drop_user", "console_restore_y") in client.calls


def test_rejections(client):
    assert upload(client, "nope", b"x").status_code == 404
    assert upload(client, "cdn", b"x").status_code == 400  # DB 없는 앱
    assert upload(client, "blog", b"x", mode="replace").status_code == 400  # 이름 확인 없음
    assert upload(client, "blog", b"x", mode="replace", confirm="blo").status_code == 400
    assert upload(client, "blog", b"").status_code == 400
    assert upload(client, "blog", b"x" * 2000).status_code == 413
    r = upload(client, "blog", b"PGDMP\x01\x0e\x00")
    assert r.status_code == 400 and "-Fc" in r.json()["detail"]
    assert client.calls == []
    assert not restore._BUSY  # 거절돼도 잠금이 남지 않는다


def test_one_restore_per_app(client):
    restore.reserve("blog")
    assert upload(client, "blog", b"SELECT 1;").status_code == 409
    restore.release("blog")
    assert upload(client, "blog", b"SELECT 1;").status_code == 202


def test_restore_into_other_app_database(client):
    r = upload(client, "blog", b"SELECT 1;\n", database="blog_logs")
    assert r.status_code == 202 and r.json()["database"] == "blog_logs"
    wait(client, r.json()["id"])
    assert client.calls[1][1] == "blog_logs" and client.calls[1][3] == "blog"  # 대상 DB, 소유자 역할은 앱
    assert upload(client, "blog", b"x", database="ghost").status_code == 400  # 다른 앱의 DB
