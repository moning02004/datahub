// backend/app/schemas.py 와 1:1 대응. 스키마를 바꾸면 여기도 같이 바꾼다.
export type Engine = "postgres" | "mysql";

export interface DiskUsage { total_bytes: number; used_bytes: number; free_bytes: number }

export interface Overview {
  disk: DiskUsage | null;
  db_postgres_bytes: number;
  db_mysql_bytes: number;
  buckets_bytes: number;
  bucket_count: number;
  volumes_bytes: number;
  backups_bytes: number;
  services: Record<string, boolean>;
}

export interface AppUsage { db_bytes: number | null; bucket_bytes: number | null; bucket_objects: number | null; volume_bytes: number | null }

export interface AppOut {
  name: string;
  db_engine: Engine | null;
  bucket: string | null;
  volume_path: string | null;
  volume_quota_gb: number | null;
  created_at: string;
  usage: AppUsage;
}

export interface DbUser { username: string; host_pattern: string | null; role: string; created_at: string }
export interface AccessKey { access_key_id: string; name: string; permission: string; expires_at: string | null; created_at: string }
export interface AppDetail extends AppOut { db_users: DbUser[]; access_keys: AccessKey[] }

export interface AppCreate {
  name: string;
  db_engine: Engine | null;
  create_bucket: boolean;
  issue_bucket_key: boolean;
  bucket_public_read: boolean;
  bucket_versioning: boolean;
  volume_quota_gb: number | null;
  volume_client: string | null;
}

export interface AppCreated { name: string; created: string[]; credentials: { env: Record<string, string>; notes: string[] } }

export interface AuditEntry { at: string; actor: string; action: string; target: string; ok: boolean; detail: Record<string, unknown> }
