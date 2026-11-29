"""RustFS(S3 호환) 조작.

- 버킷 생성/삭제/용량: 표준 S3 API(boto3)로 가능 → 구현됨
- 유저/액세스 키/정책: S3 표준이 아니라 RustFS 관리 API 필요 → TODO (CLAUDE.md 참고)
boto3 는 동기 라이브러리라 라우터에서 run_in_threadpool 로 호출한다.
"""

from functools import lru_cache

import boto3
from botocore.config import Config

from ..config import get_settings


@lru_cache
def client():
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint,
        region_name=s.s3_region,
        aws_access_key_id=s.rustfs_root_user,
        aws_secret_access_key=s.rustfs_root_password,
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 2}, connect_timeout=3, read_timeout=30),
    )


def ping() -> bool:
    try:
        client().list_buckets()
        return True
    except Exception:
        return False


def list_buckets() -> list[str]:
    return [b["Name"] for b in client().list_buckets().get("Buckets", [])]


def bucket_usage(bucket: str) -> tuple[int, int]:
    """(bytes, objects). 객체 전체를 나열하므로 큰 버킷에선 느리다.
    TODO(next): 캐시 + 백그라운드 갱신, 또는 RustFS 지표/관리 API 사용."""
    size = count = 0
    for page in client().get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            size += obj["Size"]
            count += 1
    return size, count


def create_bucket(bucket: str, versioning: bool = False) -> None:
    client().create_bucket(Bucket=bucket)
    if versioning:
        client().put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})


def delete_bucket(bucket: str) -> None:
    client().delete_bucket(Bucket=bucket)  # 비어 있을 때만 성공


def issue_bucket_key(bucket: str, name: str, permission: str) -> tuple[str, str]:
    """버킷 전용 액세스 키 발급. RustFS 관리 API(유저/서비스 계정 + 정책)가 필요하다."""
    raise NotImplementedError("RustFS admin API 연동 전 (CLAUDE.md: Next steps #1)")
