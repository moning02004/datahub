from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .services.naming import NAME_PATTERN

Engine = Literal["postgres", "mysql"]


class AppCreate(BaseModel):
    name: str = Field(pattern=NAME_PATTERN, description="소문자 시작, 소문자/숫자/하이픈, 2~32자")
    db_engine: Engine | None = "postgres"
    create_bucket: bool = True
    issue_bucket_key: bool = True
    bucket_public_read: bool = False
    bucket_versioning: bool = False
    # TODO(next): 볼륨은 호스트 에이전트가 생기면 활성화
    volume_quota_gb: int | None = None
    volume_client: str | None = None


class Credentials(BaseModel):
    """등록 직후 단 한 번만 응답에 포함된다. 서버는 저장하지 않는다."""

    env: dict[str, str]
    notes: list[str] = []


class AppCreated(BaseModel):
    name: str
    created: list[str]
    credentials: Credentials


class DbUserOut(BaseModel):
    username: str
    host_pattern: str | None
    role: str
    created_at: datetime


class AccessKeyOut(BaseModel):
    access_key_id: str
    name: str
    permission: str
    expires_at: datetime | None
    created_at: datetime


class AppUsage(BaseModel):
    db_bytes: int | None = None
    bucket_bytes: int | None = None
    bucket_objects: int | None = None
    volume_bytes: int | None = None


class AppOut(BaseModel):
    name: str
    db_engine: str | None
    bucket: str | None
    volume_path: str | None
    volume_quota_gb: int | None
    created_at: datetime
    usage: AppUsage = AppUsage()


class AppDetail(AppOut):
    db_users: list[DbUserOut] = []
    access_keys: list[AccessKeyOut] = []


class DiskUsage(BaseModel):
    total_bytes: int
    used_bytes: int
    free_bytes: int


class Overview(BaseModel):
    disk: DiskUsage | None
    db_postgres_bytes: int
    db_mysql_bytes: int
    buckets_bytes: int
    bucket_count: int
    volumes_bytes: int
    backups_bytes: int
    services: dict[str, bool]


class AuditOut(BaseModel):
    at: datetime
    actor: str
    action: str
    target: str
    ok: bool
    detail: dict
