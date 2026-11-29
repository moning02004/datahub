import os

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..schemas import Overview
from ..services import fs, mysql_admin, pg_admin, s3_admin

router = APIRouter()


async def _safe(coro, default):
    try:
        return await coro
    except Exception:
        return default


@router.get("/overview", response_model=Overview)
async def overview() -> Overview:
    s = get_settings()
    pg_up, my_up, s3_up = await pg_admin.ping(), await mysql_admin.ping(), await run_in_threadpool(s3_admin.ping)

    pg_sizes = await _safe(pg_admin.database_sizes(), {}) if pg_up else {}
    my_sizes = await _safe(mysql_admin.database_sizes(), {}) if my_up else {}

    buckets_bytes, buckets = 0, []
    if s3_up:
        buckets = await run_in_threadpool(s3_admin.list_buckets)
        for b in buckets:
            size, _ = await run_in_threadpool(s3_admin.bucket_usage, b)
            buckets_bytes += size

    return Overview(
        disk=fs.disk_usage(s.data_root),
        db_postgres_bytes=sum(pg_sizes.values()),
        db_mysql_bytes=sum(my_sizes.values()),
        buckets_bytes=buckets_bytes,
        bucket_count=len(buckets),
        volumes_bytes=await run_in_threadpool(fs.dir_size, os.path.join(s.data_root, "volumes")),
        backups_bytes=await run_in_threadpool(fs.dir_size, os.path.join(s.data_root, "backups")),
        services={"postgres": pg_up, "mysql": my_up, "rustfs": s3_up},
    )
