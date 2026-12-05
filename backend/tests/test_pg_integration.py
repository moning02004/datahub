"""실제 Postgres 로만 잡히는 실패 경로 (sqlite 단위 테스트로는 재현되지 않는다).

TEST_PG_HOST 가 있을 때만 실행한다. 예:
  docker run -d --name dcfix-pg -p 127.0.0.1:25432:5432 -e POSTGRES_USER=dbadmin -e POSTGRES_PASSWORD=fixpw \
      --tmpfs /var/lib/postgresql postgres:18
  TEST_PG_HOST=127.0.0.1 TEST_PG_PORT=25432 TEST_PG_USER=dbadmin TEST_PG_PASSWORD=fixpw pytest -q tests/test_pg_integration.py

시나리오: audit_log INSERT 를 트리거로 실패시킨다 → 장부 commit 이 실패하는 경로(감사 실패·유니크 위반 등)를 흉내.
- N1: 버킷·DB·계정 추가에서 commit 이 실패하면 방금 만든 외부 리소스를 정리하고, 원인 안내가 있는 500 을 준다.
- N2: 비밀번호 재발급 뒤 감사 기록이 실패해도 새 비밀번호는 응답에 담긴다.
"""

import asyncio
import os

import asyncpg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as dbmod
from app.config import get_settings
from app.main import app
from app.models import App, Bucket, Database, DbGrant, DbUser
from app.services import pg_admin, s3_admin

HOST = os.environ.get("TEST_PG_HOST")
pytestmark = pytest.mark.skipif(not HOST, reason="TEST_PG_HOST 없음 (실제 Postgres 통합 테스트)")
PORT = int(os.environ.get("TEST_PG_PORT", "5432"))
USER = os.environ.get("TEST_PG_USER", "postgres")
PW = os.environ.get("TEST_PG_PASSWORD", "")
META = "console_it"
APP = "audok"


async def _admin(db="postgres"):
    return await asyncpg.connect(host=HOST, port=PORT, user=USER, password=PW, database=db)


async def _exists(sql: str, arg: str) -> bool:
    c = await _admin()
    try:
        return bool(await c.fetchval(sql, arg))
    finally:
        await c.close()


async def _reset_server() -> None:
    c = await _admin()
    try:
        for db in (META, "audok", "audok_x"):
            await c.execute(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
        for role in ("audok_x", "audok"):
            await c.execute(f'DROP ROLE IF EXISTS "{role}"')
        await c.execute(f'CREATE DATABASE "{META}"')
    finally:
        await c.close()


@pytest.fixture
def pg(monkeypatch):
    s = get_settings()
    for k, v in {"pg_host": HOST, "pg_port": PORT, "pg_superuser": USER, "pg_superpass": PW}.items():
        monkeypatch.setattr(s, k, v)
    asyncio.run(_reset_server())
    url = f"postgresql+asyncpg://{USER}:{PW}@{HOST}:{PORT}/{META}"
    holder: dict = {}

    async def init():
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            await conn.run_sync(dbmod.run_migrations)
        Session = async_sessionmaker(engine, expire_on_commit=False)
        await pg_admin.create_app_db("audok", "audok", "initialpw1")
        async with Session() as ses:
            a = App(name=APP, db_engine="postgres")
            d = Database(name="audok")
            a.databases.append(d)
            owner = DbUser(username="audok", role="owner")
            owner.grants.append(DbGrant(database=d, role="owner"))
            a.db_users.append(owner)
            a.buckets.append(Bucket(name="audok-files", access="private"))
            ses.add(a)
            await ses.commit()
            # 감사 로그 INSERT 를 항상 실패시키는 트리거 → 장부 commit 실패
            await ses.execute(text(
                "CREATE FUNCTION audit_fail() RETURNS trigger LANGUAGE plpgsql AS "
                "$$BEGIN RAISE EXCEPTION 'audit insert blocked (test)'; END$$"))
            await ses.execute(text(
                "CREATE TRIGGER audit_fail BEFORE INSERT ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_fail()"))
            await ses.commit()
        await engine.dispose()

    asyncio.run(init())

    # TestClient 는 자기 이벤트 루프에서 돈다 → 엔진은 요청마다 새로 (풀 공유 안 함)
    async def session_override():
        engine = create_async_engine(url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as ses:
                yield ses
        finally:
            await engine.dispose()

    async def noop(*a, **k):
        return None

    monkeypatch.setattr("app.main.init_db", noop)
    monkeypatch.setattr("app.main.ensure_console_database", noop)
    monkeypatch.setattr("app.main.startup_hardening", noop)
    app.dependency_overrides[dbmod.get_session] = session_override

    buckets: set[str] = set()
    monkeypatch.setattr(s3_admin, "create_bucket", lambda b, v=False, d=0: buckets.add(b))
    monkeypatch.setattr(s3_admin, "delete_bucket", lambda b: buckets.discard(b))
    monkeypatch.setattr(s3_admin, "set_public_read", lambda b, on: None)
    holder["buckets"] = buckets
    with TestClient(app, headers={"X-Console-Request": "1"}) as c:
        c.buckets = buckets
        yield c
    app.dependency_overrides.clear()
    asyncio.run(_reset_server())


def test_add_bucket_commit_failure_cleans_up(pg):
    r = pg.post(f"/apps/{APP}/buckets", json={"suffix": "x"})
    assert r.status_code == 500 and "정리함" in r.json()["detail"], r.text
    assert pg.buckets == set()  # 만든 버킷을 지웠다


def test_add_database_commit_failure_cleans_up(pg):
    r = pg.post(f"/apps/{APP}/databases", json={"suffix": "x"})
    assert r.status_code == 500 and "정리함" in r.json()["detail"], r.text
    assert not asyncio.run(_exists("SELECT 1 FROM pg_database WHERE datname = $1", "audok_x"))


def test_add_user_commit_failure_cleans_up(pg):
    r = pg.post(f"/apps/{APP}/db-users", json={"suffix": "x", "grants": [{"database": "audok", "role": "readonly"}]})
    assert r.status_code == 500 and "정리함" in r.json()["detail"], r.text
    assert not asyncio.run(_exists("SELECT 1 FROM pg_roles WHERE rolname = $1", "audok_x"))


def test_reset_password_keeps_new_password_when_audit_fails(pg):
    r = pg.post(f"/apps/{APP}/db-users/audok/reset-password")
    assert r.status_code == 200, r.text
    env = r.json()["env"]
    assert env["DATABASE_URL"].endswith("/audok")
    pw = env["DATABASE_URL"].split("://audok:", 1)[1].split("@", 1)[0]

    async def login():
        c = await asyncpg.connect(host=HOST, port=PORT, user="audok", password=pw, database="audok")
        await c.close()

    asyncio.run(login())  # 응답의 비밀번호가 실제로 바뀐 비밀번호다


def test_set_grants_and_delete_user_survive_audit_failure(pg):
    # 감사 실패 시에도 ORM 만료 때문에 500 이 나지 않아야 한다 (성공한 변경을 실패로 보이지 않게)
    async def mk():
        await pg_admin.create_login("audok_x", "pw12345678")
    asyncio.run(mk())
    eng_url = f"postgresql+asyncpg://{USER}:{PW}@{HOST}:{PORT}/{META}"

    async def seed():
        engine = create_async_engine(eng_url)
        async with async_sessionmaker(engine)() as ses:
            await ses.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_fail"))
            a = (await ses.execute(text("SELECT id FROM apps WHERE name = :n"), {"n": APP})).scalar_one()
            await ses.execute(text("INSERT INTO db_users (app_id, username, role, created_at) "
                                   "VALUES (:a, 'audok_x', 'user', now())"), {"a": a})
            await ses.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_fail"))
            await ses.commit()
        await engine.dispose()
    asyncio.run(seed())

    r = pg.put(f"/apps/{APP}/db-users/audok_x/grants", json={"grants": [{"database": "audok", "role": "readonly"}]})
    assert r.status_code == 204, r.text
    r = pg.delete(f"/apps/{APP}/db-users/audok_x")
    assert r.status_code == 204, r.text
    assert not asyncio.run(_exists("SELECT 1 FROM pg_roles WHERE rolname = $1", "audok_x"))


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_ledger_check_waits_for_original_transaction(finish):
    """장부 COMMIT 이 시간 초과로 끊겨도 서버에선 커밋이 진행 중일 수 있다 → 확인은 원래 트랜잭션이 끝난 뒤에 해야
    정확하다 (프로비저닝 advisory 잠금이 풀릴 때까지 기다림). 일찍 확인하면 '저장 안 됨'으로 보고 리소스를 지운다."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services import ledger, locks

    asyncio.run(_reset_server())
    url = f"postgresql+asyncpg://{USER}:{PW}@{HOST}:{PORT}/{META}"

    async def run():
        engine = create_async_engine(url)
        try:
            async with engine.begin() as c:
                await c.execute(text("CREATE TABLE ledger_t (name text PRIMARY KEY)"))
            original = AsyncSession(engine)
            await original.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": locks.ADVISORY_KEY})
            await original.execute(text("INSERT INTO ledger_t VALUES ('blog')"))

            async def finish_later():  # 느린 디스크의 COMMIT 처럼 늦게 끝난다
                await asyncio.sleep(1.0)
                await (original.commit() if finish == "commit" else original.rollback())
                await original.close()

            t = asyncio.create_task(finish_later())
            loop = asyncio.get_running_loop()
            started = loop.time()
            async with AsyncSession(engine) as check:
                await ledger._wait_original_finished(check)
                saved = await check.scalar(text("SELECT count(*) FROM ledger_t WHERE name = 'blog'"))
                await check.rollback()
            await t
            return saved, loop.time() - started
        finally:
            await engine.dispose()

    saved, waited = asyncio.run(run())
    assert waited >= 0.9  # 끝나기 전에 확인하지 않았다
    assert saved == (1 if finish == "commit" else 0)
