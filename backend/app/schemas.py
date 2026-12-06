from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .services.naming import BUCKET_SUFFIX_PATTERN, NAME_PATTERN, USER_SUFFIX_PATTERN

Engine = Literal["postgres", "mysql"]
BucketAccess = Literal["private", "public"]


class BucketSpec(BaseModel):
    """만들 버킷 하나. 이름은 <앱이름>-<suffix>."""

    suffix: str = Field(default="files", pattern=BUCKET_SUFFIX_PATTERN)
    access: BucketAccess = "private"
    versioning: bool = False


class AppCreate(BaseModel):
    name: str = Field(pattern=NAME_PATTERN, description="소문자 시작, 소문자/숫자/하이픈, 2~32자")
    db_engine: Engine | None = "postgres"
    # 기본: 비공개 버킷 하나. 공개 버킷(정적 파일·이미지)은 {"suffix": "public", "access": "public"} 추가
    buckets: list[BucketSpec] = Field(default_factory=lambda: [BucketSpec()], max_length=5)
    issue_bucket_key: bool = True  # 앱의 모든 버킷에 읽기/쓰기 (RustFS 관리 API 연동 전 TODO)
    # TODO(next): 볼륨은 호스트 에이전트가 생기면 활성화
    volume_quota_gb: int | None = None
    volume_client: str | None = None


class Credentials(BaseModel):
    """등록 직후 단 한 번만 응답에 포함된다. 서버는 저장하지 않는다."""

    env: dict[str, str]
    notes: list[str] = []


class AppDeleted(BaseModel):
    name: str
    app_deleted: bool  # False 면 일부 리소스를 못 지워 앱이 남아 있다 (다시 삭제하면 남은 것만 다시 시도)
    deleted: list[str]  # 지운 리소스 ("버킷 shop-files" 등)
    failed: list[str]  # 못 지운 리소스 (원인은 감사 로그)


class AppCreated(BaseModel):
    name: str
    created: list[str]
    credentials: Credentials


GrantRole = Literal["readonly", "full"]


class DbGrantOut(BaseModel):
    database: str
    role: str  # owner | readonly | full


class DbUserOut(BaseModel):
    username: str
    host_pattern: str | None
    role: str  # owner | user
    created_at: datetime
    grants: list[DbGrantOut] = []


class DatabaseOut(BaseModel):
    name: str
    created_at: datetime
    bytes: int | None = None
    primary: bool = False  # 앱을 만들 때 생긴 기본 DB (<앱>)


class AccessKeyOut(BaseModel):
    access_key_id: str
    name: str
    permission: str
    expires_at: datetime | None
    created_at: datetime


class BucketOut(BaseModel):
    name: str
    access: BucketAccess
    versioning: bool
    created_at: datetime
    public_url: str | None = None  # 공개 버킷이면 객체 URL 의 앞부분 (<public_url>/<key>)
    bytes: int | None = None  # 이전 버전 포함 디스크 사용량
    objects: int | None = None  # 지금 보이는 파일 수
    version_days: int | None = None  # 버저닝 버킷: 이전 버전 보관 일수 (0 = 계속 보관)


class BucketCreate(BucketSpec):
    suffix: str = Field(pattern=BUCKET_SUFFIX_PATTERN)


class ObjectOut(BaseModel):
    key: str
    size: int
    last_modified: datetime


VERSION_ID_PATTERN = r"^[A-Za-z0-9._-]{1,128}$"


class ObjectVersionOut(BaseModel):
    version_id: str
    size: int
    last_modified: datetime
    latest: bool
    delete_marker: bool  # 지운 기록 (내용 없음)


class DeletedObjectOut(BaseModel):
    key: str
    deleted_at: datetime


class DeletedOut(BaseModel):
    objects: list[DeletedObjectOut]
    truncated: bool  # 더 있을 수 있음 (시간·개수 제한)


class VersionRef(BaseModel):
    key: str
    version_id: str = Field(pattern=VERSION_ID_PATTERN)


class ObjectRef(BaseModel):
    key: str


class PresignRequest(BaseModel):
    key: str = Field(min_length=1, max_length=1024)
    expires_seconds: int = Field(default=3600, ge=60, le=7 * 24 * 3600)  # S3 v4 서명 최대 7일
    download: bool = False  # 브라우저에서 열지 않고 내려받게 (Content-Disposition: attachment)


class PresignOut(BaseModel):
    url: str
    expires_at: datetime


class AppUsage(BaseModel):
    db_bytes: int | None = None
    bucket_bytes: int | None = None
    bucket_objects: int | None = None
    volume_bytes: int | None = None


class AppOut(BaseModel):
    name: str
    db_engine: str | None
    buckets: list[BucketOut] = []
    volume_path: str | None
    volume_quota_gb: int | None
    created_at: datetime
    usage: AppUsage = AppUsage()


class DbEndpoint(BaseModel):
    host: str
    port: int


class AppDetail(AppOut):
    db_endpoint: DbEndpoint | None = None  # 앱이 접속할 DB 서버 주소 (비밀번호 없는 접속 주소용)
    databases: list[DatabaseOut] = []
    db_users: list[DbUserOut] = []
    access_keys: list[AccessKeyOut] = []


class DiskUsage(BaseModel):
    total_bytes: int
    used_bytes: int
    free_bytes: int


class Overview(BaseModel):
    """크기·개수가 None 이면 "측정 불가" (서비스 중단·시간 초과). 0 과 구분한다."""

    disk: DiskUsage | None
    db_postgres_bytes: int | None
    db_mysql_bytes: int | None
    buckets_bytes: int | None
    bucket_count: int | None
    volumes_bytes: int | None
    backups_bytes: int | None
    services: dict[str, bool]


class AuditOut(BaseModel):
    at: datetime
    actor: str
    action: str
    target: str
    ok: bool
    detail: dict


RestoreMode = Literal["append", "replace"]


class RestoreJobOut(BaseModel):
    """덤프 복원 작업 상태. 업로드 직후 202 로 돌려주고, 이후 GET /restores/{id} 로 폴링한다."""

    id: str
    app: str
    engine: str
    database: str
    mode: RestoreMode
    filename: str
    size_bytes: int
    status: Literal["running", "ok", "failed"]
    phase: str
    bytes_read: int
    statements: int
    copy_rows: int
    skipped: dict[str, int]
    notes: list[str]
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class GrantIn(BaseModel):
    database: str
    role: GrantRole


class DbUserCreate(BaseModel):
    suffix: str = Field(pattern=USER_SUFFIX_PATTERN, description="계정 이름은 <db>_<suffix>")
    grants: list[GrantIn] = Field(min_length=1)


class GrantsUpdate(BaseModel):
    grants: list[GrantIn]  # 여기 없는 DB 권한은 회수된다


class DatabaseCreate(BaseModel):
    suffix: str = Field(pattern=USER_SUFFIX_PATTERN, description="DB 이름은 <앱>_<suffix>. 엔진은 앱의 엔진")


class DbUserSecret(BaseModel):
    """계정 추가·비밀번호 재발급 직후 한 번만 내려준다."""

    username: str
    env: dict[str, str]


Permission = Literal["rw", "ro", "wo"]


class KeyCreate(BaseModel):
    label: str = Field(default="app", pattern=r"^[a-z0-9][a-z0-9-]{0,23}$", description="키 이름은 <앱>-<label>")
    permission: Permission = "rw"
    buckets: list[str] | None = None  # 비우면 앱의 모든 버킷


class KeyCreated(BaseModel):
    access_key_id: str
    name: str
    permission: Permission
    buckets: list[str]
    env: dict[str, str]


class KeyOut(AccessKeyOut):
    app: str


class DatabaseListOut(BaseModel):
    engine: Engine
    name: str
    bytes: int
    app: str | None  # 콘솔 밖에서 만든 DB면 None


class BucketListOut(BaseModel):
    name: str
    app: str | None
    access: BucketAccess | None  # 콘솔 밖에서 만든 버킷은 알 수 없음
    bytes: int | None
    objects: int | None


class BrowseOut(BaseModel):
    bucket: str
    prefix: str
    prefixes: list[str]  # 하위 폴더 (끝이 /)
    objects: list[ObjectOut]
    next_token: str | None


class OpStepOut(BaseModel):
    label: str
    status: Literal["running", "ok", "failed"]
    ms: int  # 걸린 시간 (진행 중이면 지금까지)
    depth: int = 0  # 세부 단계(다른 단계 안)면 1 이상


class OpProgressOut(BaseModel):
    """앱 등록·DB/버킷/계정/키 추가의 진행 단계 (services/progress.py). 비밀번호·시크릿은 담지 않는다."""
    steps: list[OpStepOut]
    elapsed_ms: int


class SettingsOut(BaseModel):
    """설정 화면 (services/app_settings.py). 저장한 값이 없으면 환경변수 값."""
    bucket_version_days: int  # 버저닝 버킷의 이전 버전 보관 일수 (0 = 계속 보관)
    bucket_version_days_env: int  # .env BUCKET_VERSION_DAYS (저장한 값이 없을 때 쓰는 기본값)
    versioned_buckets: int  # 콘솔의 버저닝 버킷 수 (저장하면 이 버킷들에 규칙을 다시 넣는다)


class SystemInfo(BaseModel):
    """설정 화면 '시스템 정보'·'보안 점검' (읽기 전용 — 바꾸려면 .env)."""
    version: str  # 배포된 릴리스 (APP_VERSION)
    public_host: str  # 앱에 내려주는 DB 호스트 (설정 화면 값 → PUBLIC_HOST)
    rustfs_console: str  # RustFS 웹 콘솔 주소 (없으면 빈 값)
    pg_port: int
    mysql_port: int
    s3_endpoint: str  # 앱에 내려주는 S3 주소
    s3_region: str
    app_host_pattern: str  # MySQL 앱 계정 접속 허용 대역
    session_hours: int
    cookie_secure: bool
    security: list[str] | None  # 보안 점검에서 고칠 것 (None = 시간 안에 점검하지 못함)


ConsoleRole = Literal["owner", "admin", "viewer"]  # 최고관리자 | 중간관리자 | 보기 전용


class ConsoleUserOut(BaseModel):
    username: str
    name: str | None
    role: ConsoleRole
    last_login_at: datetime | None
    created_at: datetime
    password_changed_at: datetime
    me: bool  # 지금 로그인한 계정
    totp: bool = False  # 2단계 인증 켜짐
    recovery_left: int = 0  # 남은 복구 코드 (내 계정만)


class ConsoleUserCreate(BaseModel):
    username: str = Field(max_length=32)
    name: str = Field(default="", max_length=64)
    password: str = Field(max_length=128)
    role: ConsoleRole = "admin"


class RoleChange(BaseModel):
    role: ConsoleRole


class NameChange(BaseModel):
    name: str = Field(max_length=64)


class PasswordReset(BaseModel):
    new: str = Field(max_length=128)


class PasswordChange(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(max_length=128)


class TotpSetup(BaseModel):
    """2단계 인증 켜기 1단계: 인증 앱에 등록할 비밀키 (아직 저장 안 함)"""
    secret: str
    uri: str
    qr_svg: str


class TotpEnable(BaseModel):
    secret: str = Field(min_length=16, max_length=64, pattern=r"^[A-Z2-7]+$")
    code: str = Field(max_length=16)
    password: str = Field(max_length=128)


class PasswordConfirm(BaseModel):
    password: str = Field(max_length=128)


class RecoveryCodes(BaseModel):
    """한 번만 보여 준다 (해시만 저장)"""
    codes: list[str]


class Addresses(BaseModel):
    """설정 화면 '주소'. 빈 값 = .env 기본값 (default_* 로 보여 준다)."""
    s3_public_endpoint: str = Field(default="", max_length=255)  # fs-api: 앱·서명 URL·공개 URL 의 S3 주소
    rustfs_console_url: str = Field(default="", max_length=255)  # fs: RustFS 웹 콘솔
    db_host: str = Field(default="", max_length=253)  # 앱에 내려주는 DB 호스트
    db_port_postgres: str = Field(default="", max_length=5)  # 앱에 내려주는 포트 (빈 값 = PG_PORT)
    db_port_mysql: str = Field(default="", max_length=5)


class AddressesOut(Addresses):
    default_s3_public_endpoint: str
    default_rustfs_console_url: str
    default_db_host: str
    default_db_port_postgres: str
    default_db_port_mysql: str


class SettingsIn(BaseModel):
    bucket_version_days: int = Field(ge=0, le=3650)


class SettingsSaved(BaseModel):
    settings: SettingsOut
    applied: list[str]  # 보관 규칙을 다시 넣은 버킷
    failed: list[str]  # 못 넣은 버킷 (원인은 감사 로그) → 다시 저장하면 전부 다시 넣는다
