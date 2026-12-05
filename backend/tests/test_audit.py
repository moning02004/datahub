"""#7 감사 로그: 앱 행과 같은 트랜잭션, 실패 경로의 기록 실패가 원래 오류를 가리지 않음, 길이 제한.
#13 500 응답에 내부 예외 원문을 넣지 않는다."""

import asyncio

from app import audit
from app.deps import current_actor
from app.main import app
from app.models import AuditLog
from app.routers import apps as apps_router

from .test_apps import client  # noqa: F401  (fixture)


def _ok_bucket(monkeypatch):
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False, d=0: None)
    monkeypatch.setattr(apps_router.s3_admin, "delete_bucket", lambda b: None)


def test_long_actor_is_clipped_not_500(client, monkeypatch):  # noqa: F811
    """예전: 80자 actor → 감사 로그 commit 실패 → 500, 리소스는 남고 자격증명은 사라짐."""
    _ok_bucket(monkeypatch)
    app.dependency_overrides[current_actor] = lambda: "x" * 80
    r = client.post("/apps", json={"name": "longactor", "db_engine": "postgres"})
    assert r.status_code == 201, r.text
    assert "DATABASE_URL" in r.json()["credentials"]["env"]
    log = client.get("/audit").json()[0]
    assert log["action"] == "app.create" and len(log["actor"]) == 64


def test_audit_in_same_transaction_as_app(client, monkeypatch):  # noqa: F811
    """감사 로그 insert 가 실패하면 앱 행도 commit 되지 않고, 만든 외부 리소스는 정리된다 (리소스만 남는 일 없음)."""
    _ok_bucket(monkeypatch)

    def bad_add(session, *a, **k):
        session.add(AuditLog(actor=None, action="app.create", target="x"))  # NOT NULL 위반

    monkeypatch.setattr(apps_router.audit, "add", bad_add)
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres"})
    assert r.status_code == 500  # 이름 충돌(409)로 오해하지 않는다
    assert ("pg.drop", "shop") in client.calls and ("key.revoke", "AKTEST") in client.calls
    assert client.get("/apps/shop").status_code == 404


def test_audit_failure_on_error_path_keeps_original_error(client, monkeypatch):  # noqa: F811
    def boom(b, v=False, d=0):
        raise RuntimeError("s3 down: internal detail SELECT secret FROM x")

    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", boom)

    def add_fails(*a, **k):
        raise RuntimeError("audit db down")

    monkeypatch.setattr(audit, "add", add_fails)
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres"})
    assert r.status_code == 500
    assert "앱 등록 실패" in r.json()["detail"] and "postgres database shop" in r.json()["detail"]
    assert ("pg.drop", "shop") in client.calls


def test_500_detail_has_no_internal_exception(client, monkeypatch):  # noqa: F811
    def boom(b, v=False, d=0):
        raise RuntimeError("(asyncpg.exceptions.X) SELECT * FROM secret_table [parameters: ('pw',)]")

    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", boom)
    r = client.post("/apps", json={"name": "shop", "db_engine": None})
    assert r.status_code == 500
    assert "secret_table" not in r.text and "asyncpg" not in r.text
    log = client.get("/audit").json()[0]
    assert "secret_table" in log["detail"]["error"]  # 원문은 감사 로그에만


def test_record_never_raises():
    class S:
        def add(self, _):
            pass

        async def commit(self):
            raise RuntimeError("db down")

        async def rollback(self):
            self.rolled = True

    s = S()
    assert asyncio.run(audit.record(s, "a" * 500, "x", "y" * 500, ok=False, error="e" * 10_000)) is False
    assert s.rolled
