import type { AppCreate, AppCreated, AppDetail, AppOut, AuditEntry, Overview } from "./types";

// 서버 컴포넌트는 내부망 주소로 FastAPI 를 직접 호출, 브라우저는 /api (next.config rewrites) 로 호출
const base = () =>
  typeof window === "undefined" ? (process.env.API_INTERNAL_URL ?? "http://localhost:8000") : "/api";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${base()}${path}`, {
    cache: "no-store",
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail ?? msg; } catch {}
    throw new ApiError(res.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json() as Promise<T>;
}

export const api = {
  overview: () => req<Overview>("/overview"),
  apps: () => req<AppOut[]>("/apps"),
  app: (name: string) => req<AppDetail>(`/apps/${encodeURIComponent(name)}`),
  createApp: (body: AppCreate) => req<AppCreated>("/apps", { method: "POST", body: JSON.stringify(body) }),
  audit: (limit = 10) => req<AuditEntry[]>(`/audit?limit=${limit}`),
};
