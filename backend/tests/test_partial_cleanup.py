"""#8 실패 시 부분 생성 리소스 정리, 예약 이름 차단, 실제 서버에 이미 있는 이름은 409, 남은 리소스 정확히 표시."""

import asyncio
from contextlib import asynccontextmanager

import pytest

from app.routers import apps as apps_router
from app.services import mysql_admin, naming, pg_admin
from app.services.errors import ResourceExists

from .test_apps import client  # noqa: F401  (fixture)
from .test_accounts import client as acc_client  # noqa: F401  (fixture)

# client fixture 가 바꾸기 전의 진짜 함수
REAL_PG_CREATE = pg_admin.create_app_db


@pytest.mark.parametrize("name", [
    "console", "postgres", "template0", "template1", "admin", "root", "mysql", "sys", "information-schema",
    "performance-schema", "public", "pg", "pg-stat", "console-restore-ab", "xn--abc", "sthree-x", "amzn-s3-demo-x",
])
def test_reserved_names(name):
    with pytest.raises(ValueError):
        naming.check_new_app_name(name)


def test_reserved_includes_settings(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "pg_superuser", "dbadmin")
    with pytest.raises(ValueError):
        naming.check_new_app_name("dbadmin")
    assert naming.check_new_app_name("blog") == "blog"
    assert naming.check_new_app_name("mysql-x") == "mysql-x"  # 예약어 '포함'은 괜찮다
    assert naming.validate_name("console") == "console"  # 기존 앱 이름 검증(형식)에는 예약어를 적용하지 않는다


@pytest.mark.parametrize("suffix", ["s3alias"])
def test_bucket_forbidden_suffix(suffix):
    with pytest.raises(ValueError):
        naming.bucket_name("shop", suffix)


def test_reserved_name_rejected_before_creating_anything(client):  # noqa: F811
    for name in ("console", "postgres", "xn--abc"):
        r = client.post("/apps", json={"name": name, "db_engine": "postgres"})
        assert r.status_code == 422, (name, r.text)
    r = client.post("/apps", json={"name": "shop", "db_engine": None, "buckets": [{"suffix": "s3alias"}]})
    assert r.status_code == 422
    assert client.calls == []


class FakePg:
    """CREATE DATABASE 에서 실패하는 Postgres."""

    def __init__(self, existing_roles=(), existing_dbs=(), fail_on="CREATE DATABASE"):
        self.sql: list[str] = []
        self.roles, self.dbs, self.fail_on = set(existing_roles), set(existing_dbs), fail_on

    async def fetchval(self, q, arg):
        return 1 if (arg in self.roles if "pg_roles" in q else arg in self.dbs) else None

    async def execute(self, sql, *a):
        self.sql.append(sql)
        if self.fail_on and sql.startswith(self.fail_on):
            raise RuntimeError("database \"x\" already exists")


def _patch_pg(monkeypatch, fake):
    @asynccontextmanager
    async def connect(database="postgres"):
        yield fake

    monkeypatch.setattr(pg_admin, "connect", connect)


def test_pg_create_app_db_drops_role_on_failure(monkeypatch):
    fake = FakePg()
    _patch_pg(monkeypatch, fake)
    with pytest.raises(RuntimeError):
        asyncio.run(REAL_PG_CREATE("shop", "shop", naming.new_password()))
    assert fake.sql[0].startswith('CREATE ROLE "shop"')
    assert fake.sql[-1] == 'DROP ROLE IF EXISTS "shop"'  # 예전엔 LOGIN 역할이 남았다
    assert not any(q.startswith("DROP DATABASE") for q in fake.sql)  # 만들지 못한 DB(남의 것일 수 있음)는 건드리지 않는다


@pytest.mark.parametrize("roles,dbs", [({"shop"}, set()), (set(), {"shop"})])
def test_pg_existing_role_or_db_is_conflict(monkeypatch, roles, dbs):
    fake = FakePg(roles, dbs, fail_on=None)
    _patch_pg(monkeypatch, fake)
    with pytest.raises(ResourceExists):
        asyncio.run(REAL_PG_CREATE("shop", "shop", naming.new_password()))
    assert fake.sql == []  # 아무것도 만들지도 지우지도 않음


def test_mysql_create_app_db_cleans_up(monkeypatch):
    sql: list[str] = []

    class Cur:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, q, args=None):
            sql.append(q)
            if q.startswith("GRANT"):
                raise RuntimeError("grant failed")

        async def fetchone(self):
            return None

    class Conn:
        def cursor(self):
            return Cur()

    @asynccontextmanager
    async def connect():
        yield Conn()

    monkeypatch.setattr(mysql_admin, "connect", connect)
    with pytest.raises(RuntimeError):
        asyncio.run(mysql_admin.create_app_db("ghost", "ghost", naming.new_password(), "10.0.0.%"))
    drops = [q for q in sql if q.startswith("DROP")]
    assert drops == ["DROP USER IF EXISTS 'ghost'@'10.0.0.%'", "DROP DATABASE IF EXISTS `ghost`"]


def test_conflict_on_server_is_409(client, monkeypatch):  # noqa: F811
    async def exists(db, user, pw):
        raise ResourceExists("Postgres 데이터베이스 outside1 이(가) 이미 있어요")

    monkeypatch.setattr(apps_router.pg_admin, "create_app_db", exists)
    r = client.post("/apps", json={"name": "outside1", "db_engine": "postgres"})
    assert r.status_code == 409 and "outside1" in r.json()["detail"]
    assert ("pg.drop", "outside1") not in client.calls  # 남의 DB 를 지우지 않는다
    log = client.get("/audit").json()[0]
    assert log["ok"] is False and log["detail"]["rolled_back"] == [] and log["detail"]["leftover"] == []


def test_failure_reports_leftovers(client, monkeypatch):  # noqa: F811
    async def drop_fails(db, user):
        raise RuntimeError("pg down")

    def boom(b, v=False, d=0):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(apps_router.pg_admin, "drop_app_db", drop_fails)
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", boom)
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres"})
    assert r.status_code == 500
    detail = r.json()["detail"]
    assert "정리하지 못해" in detail and "postgres database shop" in detail
    log = client.get("/audit").json()[0]
    assert log["detail"]["leftover"] == ["postgres database shop + role shop"]
    assert log["detail"]["rolled_back"] == []


def test_failure_reports_service_leftover(client, monkeypatch):  # noqa: F811
    """서비스 함수 안의 정리가 실패해 붙인 leftover 도 응답에 나온다."""
    async def create_fails(db, user, pw):
        e = RuntimeError("create database failed")
        e.leftover = ["postgres role shop"]
        raise e

    monkeypatch.setattr(apps_router.pg_admin, "create_app_db", create_fails)
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres"})
    assert r.status_code == 500 and "postgres role shop" in r.json()["detail"]


def test_add_database_and_user_conflict_409(acc_client, monkeypatch):  # noqa: F811
    async def exists(*a):
        raise ResourceExists("이미 있어요")

    monkeypatch.setattr(pg_admin, "create_owned_database", exists)
    monkeypatch.setattr(pg_admin, "create_login", exists)
    assert acc_client.post("/apps/blog/databases", json={"suffix": "x"}).status_code == 409
    r = acc_client.post("/apps/blog/db-users", json={"suffix": "ro", "grants": [{"database": "blog", "role": "readonly"}]})
    assert r.status_code == 409
    assert not [c for c in acc_client.calls if c[0] == "pg.drop_login"]  # 만들지 않은 계정을 지우지 않는다


def test_mysql_cleanup_is_time_limited_when_server_hangs(monkeypatch):
    """N6: 관리 작업이 시간 초과로 취소된 뒤 정리(DROP)도 멈춘 서버에 걸리면, 무기한이 아니라 짧게 포기하고 남은 것을 표시한다."""
    from app.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "admin_command_timeout", 0.3)
    monkeypatch.setattr(s, "external_timeout", 0.2)

    class Cur:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, q, args=None):
            if q.startswith(("GRANT", "DROP")):
                await asyncio.sleep(3600)  # 서버가 멈춤

        async def fetchone(self):
            return None

    class Conn:
        def cursor(self):
            return Cur()

    @asynccontextmanager
    async def connect():
        yield Conn()

    monkeypatch.setattr(mysql_admin, "connect", connect)

    import time
    t = time.monotonic()
    with pytest.raises(TimeoutError) as ei:
        asyncio.run(mysql_admin.create_app_db("ghost", "ghost", naming.new_password(), "10.0.0.%"))
    assert time.monotonic() - t < 2  # 0.3초 + 정리 0.2초 × 2 (전에는 무기한)
    assert ei.value.leftover == ["mysql user ghost", "mysql database ghost"]
