import { redirect } from "next/navigation";
import type {
  AppCreate, AppCreated, Credentials, AppDeleted, AppSettings, SystemInfo, ConsoleUser, ConsoleRole, Addresses, AddressesOut, SettingsSaved, AppDatabase, AppDetail, AppOut, AuditEntry, GrantIn, Browse, Bucket, BucketListItem, BucketSpec, DatabaseItem,
  Deleted, DbUserSecret, KeyCreate, KeyCreated, KeyItem, LoginResult, Me, ObjectEntry, ObjectVersion, OpProgress, Overview, PresignRequest, Presigned, RestoreJob, TotpSetup,
  RestoreMode,
} from "./types";

// 서버 컴포넌트는 내부망 주소로 FastAPI 를 직접 호출, 브라우저는 /api (next.config rewrites) 로 호출
const isServer = typeof window === "undefined";
const base = () => (isServer ? (process.env.API_INTERNAL_URL ?? "http://localhost:8000") : "/api");

// 서버에서 부를 때 로그인 쿠키를 붙이는 함수. lib/server-api.ts 가 등록한다 (next/headers 는 서버 전용이라 분리)
let serverHeaders: (() => Promise<Record<string, string>>) | null = null;
export function setServerHeaders(fn: () => Promise<Record<string, string>>) { serverHeaders = fn; }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function req<T>(path: string, init?: RequestInit & { noRedirect?: boolean }): Promise<T> {
  const extra = isServer && serverHeaders ? await serverHeaders() : {};
  const res = await fetch(`${base()}${path}`, {
    cache: "no-store",
    ...init,
    // X-Console-Request: api 의 CSRF 방지 헤더 (backend/app/main.py RequireConsoleHeader)
    headers: { "content-type": "application/json", "x-console-request": "1", ...extra, ...(init?.headers ?? {}) },
  });
  if (res.status === 401 && !init?.noRedirect) {
    if (isServer) redirect("/login");
    window.location.href = "/login";
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail ?? msg; } catch {}
    throw new ApiError(res.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const enc = encodeURIComponent;
const post = (body?: unknown): RequestInit => ({ method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
/** 생성 요청에 진행 단계 ID 를 붙인다 → 기다리는 동안 api.op(id) 로 폴링 (components/OpProgress.tsx) */
const withOp = (init: RequestInit, opId?: string): RequestInit => (opId ? { ...init, headers: { "x-console-op": opId } } : init);

export const api = {
  login: (username: string, password: string) => req<LoginResult>("/auth/login", { ...post({ username, password }), noRedirect: true }),
  loginMfa: (ticket: string, code: string) => req<LoginResult>("/auth/login/mfa", { ...post({ ticket, code }), noRedirect: true }),
  logout: () => req<void>("/auth/logout", post()),
  me: () => req<Me>("/auth/me"),
  /** 로그인 화면용: 로그인 안 했으면 null (리다이렉트하지 않음) */
  meOrNull: () => req<Me>("/auth/me", { noRedirect: true }).catch((e) => { if (e instanceof ApiError && e.status === 401) return null; throw e; }),

  overview: () => req<Overview>("/overview"),
  apps: () => req<AppOut[]>("/apps"),
  app: (name: string) => req<AppDetail>(`/apps/${enc(name)}`),
  createApp: (body: AppCreate, opId?: string) => req<AppCreated>("/apps", withOp(post(body), opId)),
  op: (id: string) => req<OpProgress>(`/ops/${enc(id)}`),

  databases: () => req<DatabaseItem[]>("/databases"),
  buckets: () => req<BucketListItem[]>("/buckets"),
  keys: () => req<KeyItem[]>("/keys"),
  audit: (q: { limit?: number; offset?: number; action?: string; q?: string; failed?: boolean } = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== "" && v !== false) p.set(k, String(v));
    return req<AuditEntry[]>(`/audit?${p}`);
  },

  addDatabase: (app: string, suffix: string, opId?: string) =>
    req<AppDatabase>(`/apps/${enc(app)}/databases`, withOp(post({ suffix }), opId)),
  addDbUser: (app: string, suffix: string, grants: GrantIn[], opId?: string) =>
    req<DbUserSecret>(`/apps/${enc(app)}/db-users`, withOp(post({ suffix, grants }), opId)),
  setGrants: (app: string, user: string, grants: GrantIn[], opId?: string) =>
    req<void>(`/apps/${enc(app)}/db-users/${enc(user)}/grants`, withOp({ method: "PUT", body: JSON.stringify({ grants }) }, opId)),
  resetDbPassword: (app: string, user: string, opId?: string) =>
    req<DbUserSecret>(`/apps/${enc(app)}/db-users/${enc(user)}/reset-password`, withOp(post(), opId)),
  deleteDbUser: (app: string, user: string, opId?: string) =>
    req<void>(`/apps/${enc(app)}/db-users/${enc(user)}`, withOp({ method: "DELETE" }, opId)),

  issueKey: (app: string, body: KeyCreate, opId?: string) => req<KeyCreated>(`/apps/${enc(app)}/keys`, withOp(post(body), opId)),
  regenerateCredentials: (app: string, opId?: string) => req<Credentials>(`/apps/${enc(app)}/credentials`, withOp(post({}), opId)),
  deleteApp: (app: string, opId?: string) => req<AppDeleted>(`/apps/${enc(app)}`, withOp({ method: "DELETE" }, opId)),
  revokeKey: (app: string, ak: string, opId?: string) => req<void>(`/apps/${enc(app)}/keys/${enc(ak)}`, withOp({ method: "DELETE" }, opId)),

  addBucket: (app: string, spec: BucketSpec, opId?: string) => req<Bucket>(`/apps/${enc(app)}/buckets`, withOp(post(spec), opId)),
  bucketObjects: (app: string, bucket: string, prefix = "") =>
    req<ObjectEntry[]>(`/apps/${enc(app)}/buckets/${enc(bucket)}/objects?prefix=${enc(prefix)}`),
  browse: (app: string, bucket: string, prefix = "", token?: string) => {
    const p = new URLSearchParams({ prefix });
    if (token) p.set("token", token);
    return req<Browse>(`/apps/${enc(app)}/buckets/${enc(bucket)}/browse?${p}`);
  },
  downloadUrl: (app: string, bucket: string, key: string, inline = false, versionId?: string) =>
    req<Presigned>(`/apps/${enc(app)}/buckets/${enc(bucket)}/download-url?key=${enc(key)}&inline=${inline}${versionId ? `&version_id=${enc(versionId)}` : ""}`),
  settings: () => req<AppSettings>("/settings"),
  systemInfo: () => req<SystemInfo>("/settings/system"),
  users: () => req<ConsoleUser[]>("/users"),
  addresses: () => req<AddressesOut>("/settings/addresses"),
  saveAddresses: (a: Addresses) => req<AddressesOut>("/settings/addresses", { method: "PUT", body: JSON.stringify(a) }),
  addUser: (u: { username: string; name: string; password: string; role: ConsoleRole }) => req<ConsoleUser>("/users", post(u)),
  setUserRole: (username: string, role: ConsoleRole) => req<ConsoleUser>(`/users/${enc(username)}/role`, { method: "PUT", body: JSON.stringify({ role }) }),
  setUserName: (username: string, name: string, me = false) => req<ConsoleUser>(me ? "/users/me/name" : `/users/${enc(username)}/name`, { method: "PUT", body: JSON.stringify({ name }) }),
  resetPassword: (username: string, next: string) => req<void>(`/users/${enc(username)}/password`, { method: "PUT", body: JSON.stringify({ new: next }) }),
  deleteUser: (username: string) => req<void>(`/users/${enc(username)}`, { method: "DELETE" }),
  totpSetup: () => req<TotpSetup>("/users/me/totp/setup", post()),
  totpEnable: (secret: string, code: string, password: string) => req<{ codes: string[] }>("/users/me/totp", post({ secret, code, password })),
  totpDisable: (password: string) => req<void>("/users/me/totp/disable", post({ password })),
  newRecoveryCodes: (password: string) => req<{ codes: string[] }>("/users/me/totp/recovery-codes", post({ password })),
  resetTotp: (username: string) => req<void>(`/users/${enc(username)}/totp`, { method: "DELETE" }),
  changePassword: (current: string, next: string) => req<void>("/users/me/password", { method: "PUT", body: JSON.stringify({ current, new: next }) }),
  saveSettings: (bucketVersionDays: number, opId?: string) =>
    req<SettingsSaved>("/settings", withOp({ method: "PUT", body: JSON.stringify({ bucket_version_days: bucketVersionDays }) }, opId)),
  enableVersioning: (app: string, bucket: string) => req<Bucket>(`/apps/${enc(app)}/buckets/${enc(bucket)}/versioning`, { method: "PUT" }),
  objectVersions: (app: string, bucket: string, key: string) =>
    req<ObjectVersion[]>(`/apps/${enc(app)}/buckets/${enc(bucket)}/versions?key=${enc(key)}`),
  deletedObjects: (app: string, bucket: string, prefix = "") =>
    req<Deleted>(`/apps/${enc(app)}/buckets/${enc(bucket)}/deleted?prefix=${enc(prefix)}`),
  restoreVersion: (app: string, bucket: string, key: string, versionId: string) =>
    req<void>(`/apps/${enc(app)}/buckets/${enc(bucket)}/versions/restore`, post({ key, version_id: versionId })),
  undeleteObject: (app: string, bucket: string, key: string) =>
    req<void>(`/apps/${enc(app)}/buckets/${enc(bucket)}/undelete`, post({ key })),
  deleteVersion: (app: string, bucket: string, key: string, versionId: string) =>
    req<void>(`/apps/${enc(app)}/buckets/${enc(bucket)}/versions?key=${enc(key)}&version_id=${enc(versionId)}`, { method: "DELETE" }),
  deleteObject: (app: string, bucket: string, key: string) =>
    req<void>(`/apps/${enc(app)}/buckets/${enc(bucket)}/objects?key=${enc(key)}`, { method: "DELETE" }),
  presign: (app: string, bucket: string, body: PresignRequest) => req<Presigned>(`/apps/${enc(app)}/buckets/${enc(bucket)}/presign`, post(body)),

  restoreJob: (id: string) => req<RestoreJob>(`/restores/${enc(id)}`),
  appRestores: (name: string) => req<RestoreJob[]>(`/apps/${enc(name)}/restores`),
};

/**
 * 덤프 업로드 (브라우저 전용). 진행률을 받으려고 fetch 대신 XHR 을 쓴다.
 * /api/restore-upload 라우트 핸들러가 본문을 스트리밍으로 api 에 넘긴다
 * (rewrite 프록시는 본문을 메모리에 다 쌓고 10MB 에서 자르기 때문에 쓰지 않음).
 */
export function uploadRestore(
  app: string,
  file: File,
  opts: { mode: RestoreMode; confirm?: string; database: string },
  onProgress: (loaded: number, total: number) => void,
): Promise<RestoreJob> {
  const q = new URLSearchParams({ app, mode: opts.mode, filename: file.name, database: opts.database });
  if (opts.confirm) q.set("confirm", opts.confirm);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/restore-upload?${q}`);
    xhr.setRequestHeader("content-type", "application/octet-stream");
    xhr.setRequestHeader("x-console-request", "1");
    xhr.upload.onprogress = (e) => onProgress(e.loaded, e.lengthComputable ? e.total : file.size);
    xhr.onload = () => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status === 202) return resolve(body as RestoreJob);
      if (xhr.status === 401) window.location.href = "/login";
      const detail = (body as { detail?: unknown } | null)?.detail;
      reject(new ApiError(xhr.status, typeof detail === "string" ? detail : xhr.statusText || "업로드 실패"));
    };
    xhr.onerror = () => reject(new ApiError(0, "업로드 중 연결이 끊겼어요"));
    xhr.send(file);
  });
}

/** 버킷 파일 업로드 (브라우저 전용, 진행률). 같은 이름이 있으면 ApiError(409). */
export function uploadObject(
  app: string, bucket: string, key: string, file: File, overwrite: boolean,
  onProgress: (loaded: number, total: number) => void,
): Promise<ObjectEntry> {
  const q = new URLSearchParams({ app, bucket, key });
  if (overwrite) q.set("overwrite", "true");
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `/api/object-upload?${q}`);
    xhr.setRequestHeader("content-type", "application/octet-stream");
    xhr.setRequestHeader("x-console-request", "1");
    if (file.type) xhr.setRequestHeader("x-file-type", file.type);
    xhr.upload.onprogress = (e) => onProgress(e.loaded, e.lengthComputable ? e.total : file.size);
    xhr.onload = () => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status === 201) return resolve(body as ObjectEntry);
      if (xhr.status === 401) window.location.href = "/login";
      const detail = (body as { detail?: unknown } | null)?.detail;
      reject(new ApiError(xhr.status, typeof detail === "string" ? detail : xhr.statusText || "업로드 실패"));
    };
    xhr.onerror = () => reject(new ApiError(0, "업로드 중 연결이 끊겼어요"));
    xhr.send(file);
  });
}
