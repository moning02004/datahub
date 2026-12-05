"""#4 외부 서비스가 멈춰도 콘솔이 멈추지 않는다: 시간 제한 + 병렬 조회 + 실패는 None(측정 불가)."""

import asyncio
import time

import pytest

from app.config import get_settings
from app.routers import apps as apps_router
from app.services import mysql_admin, pg_admin

from .test_apps import client  # noqa: F401  (fixture)

# client fixture 가 database_sizes 를 가짜로 바꾸기 전의 진짜 함수 (내부 _database_sizes 만 바꿔 시간 제한을 검증)
REAL = {"pg": pg_admin.database_sizes, "my": mysql_admin.database_sizes}


@pytest.fixture
def short_timeout(monkeypatch):
    monkeypatch.setattr(get_settings(), "external_timeout", 0.3)


async def _hang(*_a, **_k):
    await asyncio.sleep(60)


def test_overview_survives_hung_services(client, short_timeout, monkeypatch):  # noqa: F811
    s3 = apps_router.s3_admin
    monkeypatch.setattr(pg_admin, "_ping", _hang)
    monkeypatch.setattr(pg_admin, "_database_sizes", _hang)

    async def boom():
        raise ConnectionError("mysql down")

    monkeypatch.setattr(mysql_admin, "_ping", boom)
    monkeypatch.setattr(mysql_admin, "_database_sizes", boom)
    monkeypatch.setattr(pg_admin, "database_sizes", REAL["pg"])
    monkeypatch.setattr(mysql_admin, "database_sizes", REAL["my"])
    monkeypatch.setattr(s3, "ping", lambda: True)
    monkeypatch.setattr(s3, "list_buckets", lambda: ["a", "b"])

    def usage(b, deadline=None):
        if b == "b":
            time.sleep(1)  # 큰 버킷 / 멈춘 RustFS
        return 10, 1

    monkeypatch.setattr(s3, "bucket_usage", usage)
    t = time.monotonic()
    r = client.get("/overview")
    assert r.status_code == 200, r.text
    assert time.monotonic() - t < 1.5  # 순차였다면 0.3(ping)+0.3(sizes)+1(버킷) 이상
    o = r.json()
    assert o["services"] == {"postgres": False, "mysql": False, "rustfs": True}
    assert o["db_postgres_bytes"] is None and o["db_mysql_bytes"] is None  # 0 이 아니라 측정 불가
    assert o["buckets_bytes"] is None and o["bucket_count"] == 2  # 하나라도 못 재면 합계도 None


def test_overview_bucket_error_is_isolated(client, monkeypatch):  # noqa: F811
    """예전엔 버킷 하나의 오류가 개요 전체를 500 으로 만들었다."""
    s3 = apps_router.s3_admin
    monkeypatch.setattr(s3, "ping", lambda: True)
    monkeypatch.setattr(s3, "list_buckets", lambda: ["a"])

    def usage(b, deadline=None):
        raise RuntimeError("AccessDenied")

    monkeypatch.setattr(s3, "bucket_usage", usage)
    r = client.get("/overview")
    assert r.status_code == 200 and r.json()["buckets_bytes"] is None


def test_postgres_app_detail_does_not_wait_for_mysql(client, short_timeout, monkeypatch):  # noqa: F811
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False, d=0: None)
    assert client.post("/apps", json={"name": "blog", "db_engine": "postgres"}).status_code == 201
    called = []

    async def my_sizes():
        called.append(1)
        await asyncio.sleep(60)

    async def pg_sizes():
        return {"blog": 123}

    monkeypatch.setattr(apps_router.mysql_admin, "database_sizes", my_sizes)
    monkeypatch.setattr(apps_router.pg_admin, "database_sizes", pg_sizes)
    monkeypatch.setattr(apps_router.s3_admin, "bucket_usage", lambda b, deadline=None: time.sleep(5))
    t = time.monotonic()
    d = client.get("/apps/blog").json()
    assert time.monotonic() - t < 1.5
    assert called == []  # Postgres 앱만 있으면 MySQL 은 묻지 않는다
    assert d["usage"]["db_bytes"] == 123 and d["databases"][0]["bytes"] == 123
    assert d["buckets"][0]["bytes"] is None and d["usage"]["bucket_bytes"] is None  # 측정 불가
    assert client.get("/apps").json()[0]["usage"]["bucket_bytes"] is None


@pytest.mark.parametrize("engine", ["postgres", "mysql"])
def test_driver_handshake_timeout(engine, short_timeout, monkeypatch):
    """핸드셰이크 단계에서 멈춘 서버에도 ping/조회가 시간 안에 실패한다 (aiomysql connect_timeout 은 TCP 연결에만 걸림)."""

    async def run():
        conns = []

        async def handle(reader, writer):
            conns.append(writer)
            await reader.read()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        s = get_settings()
        if engine == "postgres":
            monkeypatch.setattr(s, "pg_host", "127.0.0.1")
            monkeypatch.setattr(s, "pg_port", port)
            mod = pg_admin
        else:
            monkeypatch.setattr(s, "mysql_host", "127.0.0.1")
            monkeypatch.setattr(s, "mysql_port", port)
            mod = mysql_admin
        t = time.monotonic()
        assert await mod.ping() is False
        with pytest.raises((TimeoutError, asyncio.TimeoutError)):
            await mod.database_sizes()
        elapsed = time.monotonic() - t
        for w in conns:
            w.close()
        server.close()
        return elapsed

    assert asyncio.run(run()) < 3


def test_mysql_admin_ops_are_limited(short_timeout, monkeypatch):
    """관리 작업(DDL)도 ADMIN_COMMAND_TIMEOUT 으로 전체 시간이 제한된다."""
    monkeypatch.setattr(get_settings(), "admin_command_timeout", 0.3)

    class FakeConn:
        def cursor(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, *_a):
            await asyncio.sleep(60)

        def close(self):
            pass

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_connect():
        yield FakeConn()

    monkeypatch.setattr(mysql_admin, "connect", fake_connect)
    t = time.monotonic()
    with pytest.raises((TimeoutError, asyncio.TimeoutError)):
        asyncio.run(mysql_admin.drop_database("x"))
    assert time.monotonic() - t < 2


# ------------------------------------------------------------------ N3 메타DB 시간 제한

def test_meta_db_engine_has_timeouts():
    from app.db import _engine_kwargs
    kw = _engine_kwargs("postgresql+asyncpg://u:p@h/console")
    assert kw["connect_args"]["timeout"] > 0 and kw["connect_args"]["command_timeout"] > 0
    assert kw["pool_timeout"] > 0
    assert "connect_args" not in _engine_kwargs("sqlite+aiosqlite:///x.db")  # sqlite(테스트)에는 넣지 않는다


@pytest.mark.parametrize("exc", [TimeoutError(), ConnectionRefusedError()])
def test_meta_db_unavailable_returns_503(exc):
    from fastapi.testclient import TestClient

    from app import db as dbmod
    from app.main import app

    async def broken():
        raise exc
        yield  # noqa: unreachable — async generator 로 만들기 위해

    async def noop(*a, **k):
        return None

    app.dependency_overrides[dbmod.get_session] = broken
    mp = pytest.MonkeyPatch()
    for fn in ("init_db", "ensure_console_database", "startup_hardening"):
        mp.setattr(f"app.main.{fn}", noop)
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.get("/apps")
        assert r.status_code == 503 and "응답하지 않아요" in r.json()["detail"]
    finally:
        mp.undo()
        app.dependency_overrides.pop(dbmod.get_session, None)


# ------------------------------------------------------------------ N4 버킷 측정 전체 마감

def test_bucket_measurements_share_one_deadline(monkeypatch):
    """RustFS 가 멈춰도 버킷 수와 상관없이 EXTERNAL_TIMEOUT 하나 안에 끝난다 (전: ⌈버킷 수/8⌉ × 시간 제한)."""
    import threading

    from app.models import Bucket
    from app.services import s3_admin

    monkeypatch.setattr(get_settings(), "external_timeout", 0.3)
    release = threading.Event()
    monkeypatch.setattr(s3_admin, "bucket_usage", lambda name, deadline=None: release.wait(5))
    from datetime import UTC, datetime
    buckets = [Bucket(name=f"b{i}", access="private", versioning=False, created_at=datetime.now(UTC)) for i in range(19)]
    t = time.monotonic()
    try:
        out = asyncio.run(apps_router.buckets_out(buckets, 30))
    finally:
        release.set()
    elapsed = time.monotonic() - t
    assert all(o.bytes is None for o in out) and len(out) == 19
    assert elapsed < 0.6, elapsed  # 전에는 3 × 0.3 = 0.9초+
