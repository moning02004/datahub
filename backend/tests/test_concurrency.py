"""#5 같은 이름 동시 등록: 진 요청이 이긴 요청의 버킷을 지우면 안 된다.

가짜 RustFS 는 실제처럼 '이미 내 버킷인 이름의 CreateBucket 을 오류 없이 성공' 시킨다.
수정 전 코드에서는 4건 동시 등록 시 1건 201 + 3건 500 이었고, 이긴 앱의 버킷이 지워졌다.
"""

import asyncio
import threading
import time

import httpx
import pytest
from botocore.exceptions import ClientError

from app.main import app
from app.routers import apps as apps_router

from .test_apps import client  # noqa: F401  (fixture)


class FakeRustFS:
    def __init__(self):
        self.buckets: set[str] = set()
        self.lock = threading.Lock()

    def head_bucket(self, Bucket):
        if Bucket not in self.buckets:
            raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")

    def create_bucket(self, Bucket):
        time.sleep(0.05)  # 경쟁 구간을 넓힌다
        with self.lock:
            self.buckets.add(Bucket)  # 이미 있어도 성공 (RustFS 동작)

    def delete_bucket(self, Bucket):
        self.buckets.discard(Bucket)

    def put_bucket_versioning(self, **_):
        pass


@pytest.fixture
def rustfs(client, monkeypatch):  # noqa: F811
    fake = FakeRustFS()
    monkeypatch.setattr(apps_router.s3_admin, "client", lambda: fake)
    return fake


async def _concurrent(n: int, body: dict) -> list[int]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t", headers={"X-Console-Request": "1"}) as ac:
        rs = await asyncio.gather(*(ac.post("/apps", json=body) for _ in range(n)))
    return [r.status_code for r in rs]


def test_concurrent_same_name_keeps_winner_bucket(client, rustfs):  # noqa: F811
    codes = asyncio.run(_concurrent(4, {"name": "race2", "db_engine": None}))
    assert sorted(codes) == [201, 409, 409, 409]  # 500 이 아니라 409
    assert client.get("/apps/race2").status_code == 200
    assert "race2-files" in rustfs.buckets  # 이긴 앱의 버킷이 살아 있다
    assert ("key.revoke", "AKTEST") not in client.calls  # 진 요청은 아무것도 만들지 않았다


def test_existing_bucket_is_not_adopted_or_deleted(client, rustfs):  # noqa: F811
    """콘솔 밖에서 만든 같은 이름의 버킷: 409, 그리고 건드리지 않는다 (예전엔 '입양'했다가 실패 시 지웠다)."""
    rustfs.buckets.add("shop-files")
    r = client.post("/apps", json={"name": "shop", "db_engine": "postgres"})
    assert r.status_code == 409 and "shop-files" in r.json()["detail"]
    assert "shop-files" in rustfs.buckets
    assert ("pg.drop", "shop") in client.calls  # 먼저 만든 DB 는 정리
    assert client.get("/apps/shop").status_code == 404


def test_add_bucket_conflict(client, rustfs):  # noqa: F811
    assert client.post("/apps", json={"name": "shop", "db_engine": None}).status_code == 201
    rustfs.buckets.add("shop-logs")  # 콘솔 밖에서 만든 버킷
    assert client.post("/apps/shop/buckets", json={"suffix": "logs"}).status_code == 409
    assert "shop-logs" in rustfs.buckets


def test_integrity_error_is_409(client, rustfs, monkeypatch):  # noqa: F811
    """장부 commit 의 유니크 위반(다른 경로와 이름이 겹침)은 500 이 아니라 409."""
    from sqlalchemy.exc import IntegrityError

    async def commit_fail(self):
        raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed: buckets.name"))

    from sqlalchemy.ext.asyncio import AsyncSession
    orig = AsyncSession.commit
    state = {"n": 0}

    async def commit_once(self):
        state["n"] += 1
        if state["n"] == 1:
            await commit_fail(self)
        return await orig(self)

    monkeypatch.setattr(AsyncSession, "commit", commit_once)
    r = client.post("/apps", json={"name": "dup", "db_engine": None})
    assert r.status_code == 409
    assert rustfs.buckets == set()  # 내가 만든 버킷은 정리
