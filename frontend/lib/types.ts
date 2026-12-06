// backend/app/schemas.py 와 1:1 대응. 스키마를 바꾸면 여기도 같이 바꾼다.
export type Engine = "postgres" | "mysql";

export interface DiskUsage { total_bytes: number; used_bytes: number; free_bytes: number }

/** 크기·개수가 null = 측정 불가 (서비스 중단·시간 초과) */
export interface Overview {
  disk: DiskUsage | null;
  db_postgres_bytes: number | null;
  db_mysql_bytes: number | null;
  buckets_bytes: number | null;
  bucket_count: number | null;
  volumes_bytes: number | null;
  backups_bytes: number | null;
  services: Record<string, boolean>;
}

export interface AppUsage { db_bytes: number | null; bucket_bytes: number | null; bucket_objects: number | null; volume_bytes: number | null }

export type BucketAccess = "private" | "public";

export interface Bucket {
  name: string;
  access: BucketAccess;
  versioning: boolean;
  created_at: string;
  /** 공개 버킷이면 객체 URL 앞부분: `${public_url}/${key}` */
  public_url: string | null;
  /** 이전 버전까지 포함한 디스크 사용량 */
  bytes: number | null;
  /** 지금 보이는 파일 수 */
  objects: number | null;
  /** 버저닝 버킷: 이전 버전 보관 일수 (0 = 계속 보관) */
  version_days: number | null;
}

export interface BucketSpec { suffix: string; access: BucketAccess; versioning: boolean }
export interface ObjectEntry { key: string; size: number; last_modified: string }
export interface PresignRequest { key: string; expires_seconds: number; download: boolean }
export interface Presigned { url: string; expires_at: string }

export interface AppOut {
  name: string;
  db_engine: Engine | null;
  buckets: Bucket[];
  volume_path: string | null;
  volume_quota_gb: number | null;
  created_at: string;
  usage: AppUsage;
}

export type GrantRole = "readonly" | "full";
export interface DbGrant { database: string; role: "owner" | GrantRole }
/** role: owner(앱 소유자, 모든 앱 DB 소유) | user. DB별 권한은 grants */
export interface DbUser { username: string; host_pattern: string | null; role: "owner" | "user"; created_at: string; grants: DbGrant[] }
export interface AppDatabase { name: string; created_at: string; bytes: number | null; primary: boolean }
export interface AccessKey { access_key_id: string; name: string; permission: string; expires_at: string | null; created_at: string }
export interface AppDetail extends AppOut { db_endpoint: { host: string; port: number } | null; databases: AppDatabase[]; db_users: DbUser[]; access_keys: AccessKey[] }

export interface AppCreate {
  name: string;
  db_engine: Engine | null;
  buckets: BucketSpec[];
  issue_bucket_key: boolean;
  volume_quota_gb: number | null;
  volume_client: string | null;
}

/** 앱 삭제 결과. app_deleted=false 면 일부 리소스를 못 지워 앱이 남아 있다 (다시 삭제하면 남은 것만) */
export interface AppDeleted { name: string; app_deleted: boolean; deleted: string[]; failed: string[] }

export interface Credentials { env: Record<string, string>; notes: string[] }

export interface AppCreated { name: string; created: string[]; credentials: Credentials }

export interface AuditEntry { at: string; actor: string; action: string; target: string; ok: boolean; detail: Record<string, unknown> }

export type RestoreMode = "append" | "replace";

/** 덤프 복원 작업. 업로드 직후 202 로 받고, 이후 /restores/{id} 로 폴링 */
export interface RestoreJob {
  id: string;
  app: string;
  engine: Engine;
  database: string;
  mode: RestoreMode;
  filename: string;
  size_bytes: number;
  status: "running" | "ok" | "failed";
  phase: string;
  bytes_read: number;
  statements: number;
  copy_rows: number;
  skipped: Record<string, number>;
  notes: string[];
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export type ConsoleRole = "owner" | "admin" | "viewer";
export interface Me { username: string; name: string | null; role: ConsoleRole }
/** 로그인 결과: mfa_required 면 세션 없음 → ticket + 인증 앱 코드로 2단계 */
export interface LoginResult extends Me { mfa_required: boolean; ticket: string | null }
/** 2단계 인증 켜기 1단계 (아직 저장 안 됨) */
export interface TotpSetup { secret: string; uri: string; qr_svg: string }

export interface DbUserSecret { username: string; env: Record<string, string> }

export type Permission = "rw" | "ro" | "wo";
export interface KeyCreate { label: string; permission: Permission; buckets: string[] | null }
export interface KeyCreated { access_key_id: string; name: string; permission: Permission; buckets: string[]; env: Record<string, string> }
export interface KeyItem extends AccessKey { app: string }

export interface DatabaseItem { engine: Engine; name: string; bytes: number; app: string | null }
export interface BucketListItem { name: string; app: string | null; access: BucketAccess | null; bytes: number | null; objects: number | null }

export interface ObjectVersion { version_id: string; size: number; last_modified: string; latest: boolean; delete_marker: boolean }
export interface DeletedObject { key: string; deleted_at: string }
export interface Deleted { objects: DeletedObject[]; truncated: boolean }
export interface Browse { bucket: string; prefix: string; prefixes: string[]; objects: ObjectEntry[]; next_token: string | null }

export interface GrantIn { database: string; role: GrantRole }

/** 생성 작업의 진행 단계 (backend schemas.OpProgressOut, services/progress.py). 비밀번호·시크릿은 담지 않는다 */
export type OpStatus = "running" | "ok" | "failed";
export interface OpStep { label: string; status: OpStatus; ms: number; depth?: number }  // depth: 세부 단계면 1+
export interface OpProgress { steps: OpStep[]; elapsed_ms: number }

/** 설정 화면 (재시작 없이 적용). 저장한 값이 없으면 .env 값 */
export interface AppSettings {
  /** 버저닝 버킷의 이전 버전 보관 일수 (0 = 계속 보관) */
  bucket_version_days: number;
  /** .env BUCKET_VERSION_DAYS (저장한 값이 없을 때의 기본값) */
  bucket_version_days_env: number;
  versioned_buckets: number;
}
/** 콘솔 로그인 계정 */
export interface ConsoleUser {
  username: string; name: string | null; role: ConsoleRole; last_login_at: string | null;
  created_at: string; password_changed_at: string; me: boolean;
  totp: boolean; recovery_left: number;
}

/** 설정 화면 시스템 정보·보안 점검 (읽기 전용, .env 값) */
/** 설정 화면 주소 (빈 값 = .env 기본값) */
export interface Addresses { s3_public_endpoint: string; rustfs_console_url: string; db_host: string; db_port_postgres: string; db_port_mysql: string }
export interface AddressesOut extends Addresses {
  default_s3_public_endpoint: string; default_rustfs_console_url: string; default_db_host: string;
  default_db_port_postgres: string; default_db_port_mysql: string;
}

export interface SystemInfo {
  version: string;
  public_host: string;
  rustfs_console: string;
  pg_port: number;
  mysql_port: number;
  s3_endpoint: string;
  s3_region: string;
  app_host_pattern: string;
  session_hours: number;
  cookie_secure: boolean;
  /** 고칠 것 (null = 시간 안에 점검하지 못함) */
  security: string[] | null;
}
export interface SettingsSaved { settings: AppSettings; applied: string[]; failed: string[] }
