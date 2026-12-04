"""전체 목록 페이지용: 데이터베이스, 버킷, 액세스 키 (콘솔 밖에서 만든 것도 표시)."""

import asyncio
import time

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..db import get_session
from ..models import AccessKey, App, Bucket, Database
from ..schemas import BucketListOut, DatabaseListOut, KeyOut
from ..services import mysql_admin, pg_admin, s3_admin
from ..services.limits import gather_limited, measure

router = APIRouter()

_INTERNAL = ("__restore", "__old")  # 덤프 복원 중 임시 DB


@router.get("/databases", response_model=list[DatabaseListOut])
async def databases(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(Database.name, App.name, App.db_engine).join(App))).all()
    owner = {(engine, db): app for db, app, engine in rows}
    out: list[DatabaseListOut] = []
    results = await asyncio.gather(measure(pg_admin.database_sizes(), "pg sizes"),
                                   measure(mysql_admin.database_sizes(), "mysql sizes"))
    for engine, sizes in zip(("postgres", "mysql"), results, strict=True):
        if sizes is None:
            continue
        out += [DatabaseListOut(engine=engine, name=n, bytes=b, app=owner.get((engine, n)))
                for n, b in sizes.items() if not n.endswith(_INTERNAL)]
    return sorted(out, key=lambda d: (d.app is None, d.engine, d.name))


@router.get("/buckets", response_model=list[BucketListOut])
async def buckets(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(Bucket, App.name).join(App))).all()
    known = {b.name: (b, app) for b, app in rows}
    names = await measure(run_in_threadpool(s3_admin.list_buckets), "s3 list_buckets")
    if names is None:
        names = list(known)
    deadline = time.monotonic() + get_settings().external_timeout
    usages = await gather_limited(
        measure(run_in_threadpool(s3_admin.bucket_usage, n, deadline), f"bucket {n}", deadline=deadline) for n in names
    )
    out = []
    for n, usage in zip(names, usages, strict=True):
        b, app = known.get(n, (None, None))
        size, count = usage if usage is not None else (None, None)
        out.append(BucketListOut(name=n, app=app, access=b.access if b else None, bytes=size, objects=count))
    return sorted(out, key=lambda x: (x.app is None, x.name))


@router.get("/keys", response_model=list[KeyOut])
async def keys(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(AccessKey, App.name).join(App).order_by(AccessKey.created_at.desc()))).all()
    return [KeyOut(app=app, **{f: getattr(k, f) for f in ("access_key_id", "name", "permission", "expires_at", "created_at")})
            for k, app in rows]
