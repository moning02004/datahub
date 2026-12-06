"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError, api } from "@/lib/api";
import type { AddressesOut } from "@/lib/types";

const URL_RE = /^https?:\/\/[A-Za-z0-9.-]+(:\d{1,5})?\/?$/;
const HOST_RE = /^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$/;

/** 설정 화면: 앱에 내려주는 주소 (S3 API·RustFS 콘솔·DB 호스트). 빈 칸이면 .env 기본값 */
export default function AddressesCard({ initial }: { initial: AddressesOut }) {
  const router = useRouter();
  const [v, setV] = useState({ s3: initial.s3_public_endpoint, fs: initial.rustfs_console_url, db: initial.db_host });
  const [saved, setSaved] = useState(v);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bad = {
    s3: v.s3.trim() !== "" && !URL_RE.test(v.s3.trim()),
    fs: v.fs.trim() !== "" && !URL_RE.test(v.fs.trim()),
    db: v.db.trim() !== "" && !HOST_RE.test(v.db.trim()),
  };
  const changed = v.s3 !== saved.s3 || v.fs !== saved.fs || v.db !== saved.db;
  const set = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => { setV({ ...v, [k]: e.target.value }); setDone(false); };

  async function save() {
    setBusy(true); setError(null);
    try {
      const r = await api.saveAddresses({ s3_public_endpoint: v.s3, rustfs_console_url: v.fs, db_host: v.db });
      const next = { s3: r.s3_public_endpoint, fs: r.rustfs_console_url, db: r.db_host };
      setV(next); setSaved(next); setDone(true); router.refresh();
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); } finally { setBusy(false); }
  }

  const field = (k: keyof typeof v, label: string, placeholder: string, err: string) => (
    <label className="field">
      <span>{label}</span>
      <input type="text" value={v[k]} onChange={set(k)} placeholder={placeholder} autoComplete="off" spellCheck={false} disabled={busy} />
      {bad[k] && <span className="hint" style={{ color: "var(--danger)" }}>{err}</span>}
    </label>
  );

  return (
    <section className="card">
      <div className="card-header"><div><h2>주소</h2></div></div>
      <div className="card-body" style={{ display: "grid", gap: 16, maxWidth: 560 }}>
        {field("s3", "S3 API (fs-api)", initial.default_s3_public_endpoint || "https://fs-api.example.com", "예: https://fs-api.example.com (경로 없이)")}
        {field("fs", "RustFS 콘솔 (fs)", initial.default_rustfs_console_url || "https://fs.example.com", "예: https://fs.example.com (경로 없이)")}
        {field("db", "DB 호스트", initial.default_db_host, "도메인이나 IP 만 (예: db.example.com)")}
        <span className="hint">빈 칸이면 .env 값을 써요. 이미 만든 앱의 설정 파일은 바뀌지 않아요.</span>
        <div className="inline" style={{ gap: 10 }}>
          <button type="button" className="btn btn-primary" onClick={save} disabled={!changed || busy || bad.s3 || bad.fs || bad.db}>{busy ? "저장하는 중…" : "저장"}</button>
          {done && !changed && <span className="small" style={{ color: "var(--ok)" }}>저장했어요</span>}
        </div>
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </div>
    </section>
  );
}
