"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { AppCreated, Engine } from "@/lib/types";

const NAME_RE = /^[a-z][a-z0-9-]{1,31}$/;

export default function NewAppForm() {
  const [name, setName] = useState("");
  const [useDb, setUseDb] = useState(true);
  const [engine, setEngine] = useState<Engine>("postgres");
  const [useBucket, setUseBucket] = useState(true);
  const [issueKey, setIssueKey] = useState(true);
  const [publicRead, setPublicRead] = useState(false);
  const [versioning, setVersioning] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AppCreated | null>(null);
  const [reveal, setReveal] = useState(false);

  const valid = NAME_RE.test(name);
  const db = name.replaceAll("-", "_");

  const plan = useMemo(() => {
    if (!valid) return [];
    const p: { title: string; detail: string }[] = [];
    if (useDb) {
      p.push({ title: `${engine === "mysql" ? "MySQL" : "Postgres"} 데이터베이스`, detail: `CREATE DATABASE ${db}` });
      p.push({ title: "DB 유저 + 권한", detail: `${db} · 이 DB에만 전체 권한` });
    }
    if (useBucket) {
      p.push({ title: "버킷", detail: `${name}-files` });
      if (issueKey) p.push({ title: "액세스 키 + 정책", detail: `${name}-files/* 읽기·쓰기 (TODO: RustFS 관리 API)` });
    }
    p.push({ title: "감사 로그 기록", detail: "app.create" });
    return p;
  }, [valid, useDb, engine, useBucket, issueKey, name, db]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.createApp({
        name,
        db_engine: useDb ? engine : null,
        create_bucket: useBucket,
        issue_bucket_key: useBucket && issueKey,
        bucket_public_read: publicRead,
        bucket_versioning: versioning,
        volume_quota_gb: null,
        volume_client: null,
      });
      setResult(r);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  const envText = result
    ? Object.entries(result.credentials.env)
        .map(([k, v]) => `${k}=${reveal || !/PASSWORD|SECRET/.test(k) ? v : "••••••••••••"}`)
        .join("\n")
    : "";
  const copyText = result ? Object.entries(result.credentials.env).map(([k, v]) => `${k}=${v}`).join("\n") : "";

  return (
    <div className="row" style={{ gap: 28 }}>
      <form onSubmit={submit} className="panel" style={{ flex: "3 1 560px", minWidth: 0 }}>
        <Step n="01">
          <label htmlFor="appname" style={{ fontWeight: 600, fontSize: 15 }}>앱 이름</label>
          <input id="appname" type="text" value={name} onChange={(e) => setName(e.target.value.trim())} placeholder="ghost" autoComplete="off" />
          <div className="muted" style={{ fontSize: 12, color: name && !valid ? "var(--danger)" : undefined }}>
            소문자로 시작, 소문자·숫자·하이픈 2~32자. DB·유저·버킷 이름의 접두어로 쓰여요.
          </div>
        </Step>

        <Step n="02" active={useDb}>
          <Check checked={useDb} onChange={setUseDb} label="데이터베이스" strong />
          {useDb && (
            <fieldset style={{ border: 0, margin: 0, padding: 0, display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 10 }}>
              <legend className="muted" style={{ fontSize: 12, marginBottom: 8 }}>엔진</legend>
              <EngineOption value="postgres" current={engine} onPick={setEngine} title="PostgreSQL 18" sub="대부분의 앱" color="var(--c-bucket)" />
              <EngineOption value="mysql" current={engine} onPick={setEngine} title="MySQL 8.4" sub="Ghost 등 MySQL 전용 앱" color="var(--c-db)" />
            </fieldset>
          )}
        </Step>

        <Step n="03" active={useBucket}>
          <Check checked={useBucket} onChange={setUseBucket} label="버킷 (S3)" strong />
          {useBucket && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className="mono muted" style={{ fontSize: 13 }}>{valid ? `${name}-files` : "<앱이름>-files"}</div>
              <Check checked={issueKey} onChange={setIssueKey} label="이 버킷 전용 액세스 키 발급 (읽기/쓰기)" />
              <Check checked={publicRead} onChange={setPublicRead} label="공개 읽기 (정적 파일 · CDN 오리진) — TODO" />
              <Check checked={versioning} onChange={setVersioning} label="버저닝" />
            </div>
          )}
        </Step>

        <Step n="04">
          <Check checked={false} onChange={() => {}} label="볼륨 (NFS 폴더) — 호스트 에이전트 연동 후 사용 가능" strong disabled />
        </Step>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, padding: "18px 24px", borderTop: "1px solid var(--line)", background: "var(--sunken)", borderRadius: "0 0 8px 8px" }}>
          <Link href="/" className="btn" style={{ height: 44 }}>취소</Link>
          <button type="submit" className="btn btn-primary" style={{ height: 44 }} disabled={!valid || busy || !!result}>
            {busy ? "만드는 중…" : "등록하기"}
          </button>
        </div>
      </form>

      <aside style={{ flex: "2 1 400px", minWidth: 0, display: "flex", flexDirection: "column", gap: 20 }}>
        <section className="panel" aria-label="만들어질 것" style={{ overflow: "hidden" }}>
          <div className="between panel-pad" style={{ borderBottom: "1px solid var(--line)" }}>
            <h2 style={{ fontSize: 15 }}>만들어질 것</h2>
            <span className="mono muted" style={{ fontSize: 11 }}>DRY RUN</span>
          </div>
          <div className="mono" style={{ padding: "8px 18px 14px", fontSize: 12.5, lineHeight: 1.5 }}>
            {plan.length === 0 && <div className="muted" style={{ padding: "7px 0" }}>앱 이름을 입력하세요.</div>}
            {plan.map((p) => (
              <div key={p.title} style={{ display: "flex", gap: 10, padding: "7px 0" }}>
                <span style={{ color: "var(--accent-ink)" }}>+</span>
                <div><div style={{ fontFamily: "var(--font-sans)", fontWeight: 500, fontSize: 13.5 }}>{p.title}</div><div className="muted">{p.detail}</div></div>
              </div>
            ))}
          </div>
        </section>

        {error && <div className="notice notice-danger" role="alert">{error}</div>}

        {result && (
          <section aria-label="등록 결과" style={{ border: "1px solid var(--acc-line)", background: "var(--acc-bg)", borderRadius: 8, overflow: "hidden" }}>
            <div className="panel-pad" style={{ borderBottom: "1px solid var(--acc-line)" }}>
              <h2 style={{ fontSize: 15, color: "var(--accent-ink)" }}>등록 완료 · 접속 정보 (.env)</h2>
            </div>
            <pre className="code">{envText}</pre>
            <div style={{ padding: "0 18px 16px", display: "flex", flexDirection: "column", gap: 12 }}>
              {result.credentials.notes.map((n) => <div key={n} className="notice notice-warn">{n}</div>)}
              <div className="notice notice-warn">비밀번호와 시크릿은 이 화면을 닫으면 다시 볼 수 없어요.</div>
              <div style={{ display: "flex", gap: 10 }}>
                <button type="button" className="btn btn-primary" onClick={() => navigator.clipboard.writeText(copyText)}>복사</button>
                <button type="button" className="btn" onClick={() => setReveal((v) => !v)}>{reveal ? "시크릿 숨기기" : "시크릿 보기"}</button>
                <Link href={`/apps/${result.name}`} className="btn">앱 상세로</Link>
              </div>
            </div>
          </section>
        )}
      </aside>
    </div>
  );
}

function Step({ n, active = true, children }: { n: string; active?: boolean; children: React.ReactNode }) {
  return (
    <section style={{ padding: "22px 24px", display: "grid", gridTemplateColumns: "56px 1fr", gap: 16, borderTop: n === "01" ? undefined : "1px solid var(--line)" }}>
      <div className="mono" style={{ fontSize: 13, paddingTop: 2, color: active && n !== "01" ? "var(--accent-ink)" : "var(--muted)" }}>{n}</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>{children}</div>
    </section>
  );
}

function Check({ checked, onChange, label, strong, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; strong?: boolean; disabled?: boolean }) {
  return (
    <label style={{ display: "flex", alignItems: "center", gap: 10, fontWeight: strong ? 600 : 400, fontSize: strong ? 15 : 14, opacity: disabled ? 0.5 : 1 }}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

function EngineOption({ value, current, onPick, title, sub, color }: { value: Engine; current: Engine; onPick: (e: Engine) => void; title: string; sub: string; color: string }) {
  const on = value === current;
  return (
    <label style={{ display: "flex", gap: 12, alignItems: "center", border: `1px solid ${on ? color : "var(--line2)"}`, borderRadius: 6, padding: 14, cursor: "pointer" }}>
      <input type="radio" name="engine" checked={on} onChange={() => onPick(value)} />
      <span><span style={{ fontWeight: 600, color }}>{title}</span><br /><span className="muted" style={{ fontSize: 12 }}>{sub}</span></span>
    </label>
  );
}
