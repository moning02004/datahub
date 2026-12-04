"""진행 단계 표시(services/progress.py)와 결과를 모르는 장부 commit 처리(services/ledger.py).

느린 디스크(HDD)에서 메타DB COMMIT 이 10초 시간 제한에 걸렸는데 서버에선 커밋이 끝나, 장부에는 앱이 있는데
리소스는 지워지는 일이 있었다 → 시간 초과면 장부를 다시 확인한다.
"""

import asyncio

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as dbmod
from app.routers import apps as apps_router
from app.services import ledger, progress

from .test_apps import client  # noqa: F401  (fixture)

OP = "op-test-12345678"


@pytest.fixture
def s3(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", lambda b, v=False: client.calls.append(("s3.create", b)))
    monkeypatch.setattr(apps_router.s3_admin, "delete_bucket", lambda b: client.calls.append(("s3.delete", b)))
    return client


def _commit_fails_once(monkeypatch, *, really_commit: bool):
    """첫 commit 만 시간 초과로 실패시킨다 (really_commit=True 면 실제로는 저장한 뒤 실패 = 결과 불명이지만 저장됨)."""
    real = AsyncSession.commit
    state = {"n": 0}

    async def commit(self):
        state["n"] += 1
        if state["n"] == 1:
            if really_commit:
                await real(self)
            raise TimeoutError("COMMIT 시간 초과 (가짜)")
        return await real(self)

    monkeypatch.setattr(AsyncSession, "commit", commit)


def test_steps_are_polled_and_audited(s3):
    r = s3.post("/apps", json={"name": "blog", "db_engine": "postgres"}, headers={"X-Console-Op": OP})
    assert r.status_code == 201, r.text
    p = s3.get(f"/ops/{OP}").json()
    labels = [x["label"] for x in p["steps"]]
    assert labels[0].startswith("차례 기다리기")
    assert "버킷 blog-files 만들기" in labels and "앱 전용 액세스 키 발급" in labels
    assert labels[-1] == "장부에 저장 (commit)"
    assert all(x["status"] == "ok" and x["ms"] >= 0 for x in p["steps"])
    # 걸린 시간은 감사 로그에도 (commit 단계는 같은 트랜잭션이라 빠진다)
    log = s3.get("/audit").json()
    steps = log[0]["detail"]["steps"]
    assert [x["step"] for x in steps][:2] == labels[:2] and all(x["ok"] for x in steps)
    # 단계 이름·진행 정보에 비밀은 없다
    secret = r.json()["credentials"]["env"]["S3_SECRET_ACCESS_KEY"]
    assert secret not in str(p) and secret not in str(steps)


def test_unknown_or_bad_op_id(s3):
    assert s3.get("/ops/none-such-op-id").status_code == 404
    r = s3.post("/apps", json={"name": "blog", "db_engine": None, "buckets": []}, headers={"X-Console-Op": "x/../y"})
    assert r.status_code == 201
    assert s3.get("/ops/x/../y").status_code == 404


def test_failed_step_is_marked(s3, monkeypatch):
    def boom(b, v=False):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(apps_router.s3_admin, "create_bucket", boom)
    r = s3.post("/apps", json={"name": "shop", "db_engine": "postgres"}, headers={"X-Console-Op": OP})
    assert r.status_code == 500
    steps = {x["label"]: x["status"] for x in s3.get(f"/ops/{OP}").json()["steps"]}
    assert steps["버킷 shop-files 만들기"] == "failed"
    assert any(k.startswith("되돌리기: postgres database shop") and v == "ok" for k, v in steps.items())


def test_commit_timeout_but_saved_is_success(s3, monkeypatch):
    _commit_fails_once(monkeypatch, really_commit=True)
    r = s3.post("/apps", json={"name": "blog", "db_engine": "postgres"})
    assert r.status_code == 201, r.text
    assert r.json()["credentials"]["env"]["DATABASE_URL"]  # 한 번만 보여 줄 접속 정보를 잃지 않는다
    assert ("pg.drop", "blog") not in s3.calls and not any(c[0] == "s3.delete" for c in s3.calls)
    assert s3.get("/apps/blog").status_code == 200


def test_commit_timeout_not_saved_rolls_back(s3, monkeypatch):
    _commit_fails_once(monkeypatch, really_commit=False)
    r = s3.post("/apps", json={"name": "blog", "db_engine": "postgres"})
    assert r.status_code == 500, r.text
    assert ("pg.drop", "blog") in s3.calls and ("s3.delete", "blog-files") in s3.calls
    assert s3.get("/apps/blog").status_code == 404


def test_commit_result_unknown_keeps_resources(s3, monkeypatch):
    _commit_fails_once(monkeypatch, really_commit=False)

    async def cannot_check(s):
        raise TimeoutError("확인도 실패")

    monkeypatch.setattr(ledger, "_wait_original_finished", cannot_check)
    r = s3.post("/apps", json={"name": "blog", "db_engine": "postgres"})
    assert r.status_code == 503, r.text
    assert "지우지 않았어요" in r.json()["detail"] and "blog-files" in r.json()["detail"]
    assert ("pg.drop", "blog") not in s3.calls and not any(c[0] == "s3.delete" for c in s3.calls)
    log = s3.get("/audit").json()
    assert log[0]["ok"] is False and "bucket blog-files" in log[0]["detail"]["leftover"]


def test_add_bucket_commit_timeout_but_saved(s3, monkeypatch):
    assert s3.post("/apps", json={"name": "blog", "db_engine": None, "buckets": []}).status_code == 201
    _commit_fails_once(monkeypatch, really_commit=True)
    r = s3.post("/apps/blog/buckets", json={"suffix": "media"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "blog-media"
    assert ("s3.delete", "blog-media") not in s3.calls


def test_is_ambiguous():
    assert ledger.is_ambiguous(TimeoutError())
    try:
        try:
            raise TimeoutError()
        except TimeoutError as inner:
            raise sa_exc.OperationalError("COMMIT", {}, inner) from inner
    except sa_exc.OperationalError as e:
        assert ledger.is_ambiguous(e)
    assert not ledger.is_ambiguous(sa_exc.IntegrityError("INSERT", {}, Exception("unique")))
    assert not ledger.is_ambiguous(RuntimeError("boom"))


def test_service_steps_attach_to_current_op():
    async def run():
        op = progress.begin(None)
        async with progress.step("바깥"):
            async with progress.step("안쪽"):
                pass
        return [s.label for s in op.steps]

    assert asyncio.run(run()) == ["바깥", "안쪽"]


def test_meta_db_commits_without_waiting_for_fsync():
    kw = dbmod._engine_kwargs("postgresql+asyncpg://u:p@h/console")
    assert kw["connect_args"]["server_settings"] == {"synchronous_commit": "off"}
    assert "connect_args" not in dbmod._engine_kwargs("sqlite+aiosqlite:///x.db")
