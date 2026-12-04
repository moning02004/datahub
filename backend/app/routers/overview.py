import asyncio
import os
import time

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..schemas import Overview
from ..services import fs, mysql_admin, pg_admin, s3_admin
from ..services.limits import gather_limited, measure

router = APIRouter()


def _total(sizes: dict[str, int] | None) -> int | None:
    return None if sizes is None else sum(sizes.values())


async def _buckets_usage() -> tuple[int | None, int | None]:
    """(합계 bytes, 버킷 수). 버킷 하나라도 측정하지 못하면 합계는 None (일부만 더한 값은 오해를 부른다)."""
    names = await measure(run_in_threadpool(s3_admin.list_buckets), "s3 list_buckets")
    if names is None:
        return None, None
    deadline = time.monotonic() + get_settings().external_timeout
    sizes = await gather_limited(
        measure(run_in_threadpool(s3_admin.bucket_usage, b, deadline), f"bucket {b}", deadline=deadline) for b in names
    )
    if any(x is None for x in sizes):
        return None, len(names)
    return sum(size for size, _ in sizes), len(names)


@router.get("/overview", response_model=Overview)
async def overview() -> Overview:
    """외부 서비스 조회는 모두 병렬 + 시간 제한. 멈춘 서비스는 '중단', 그 값은 None(측정 불가)."""
    s = get_settings()
    vol, bak = os.path.join(s.data_root, "volumes"), os.path.join(s.data_root, "backups")
    pg_up, my_up, s3_up, pg_sizes, my_sizes, (buckets_bytes, bucket_count), vol_bytes, bak_bytes, disk = (
        await asyncio.gather(
            pg_admin.ping(),
            mysql_admin.ping(),
            measure(run_in_threadpool(s3_admin.ping), "s3 ping"),
            measure(pg_admin.database_sizes(), "pg sizes"),
            measure(mysql_admin.database_sizes(), "mysql sizes"),
            _buckets_usage(),
            measure(run_in_threadpool(fs.dir_size, vol), "volumes"),
            measure(run_in_threadpool(fs.dir_size, bak), "backups"),
            measure(run_in_threadpool(fs.disk_usage, fs.disk_path(s.data_root)), "disk"),
        )
    )
    return Overview(
        disk=disk,
        db_postgres_bytes=_total(pg_sizes),
        db_mysql_bytes=_total(my_sizes),
        buckets_bytes=buckets_bytes,
        bucket_count=bucket_count,
        volumes_bytes=vol_bytes,
        backups_bytes=bak_bytes,
        services={"postgres": pg_up, "mysql": my_up, "rustfs": bool(s3_up)},
    )
