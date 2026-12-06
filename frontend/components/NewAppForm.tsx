"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { AppCreated, BucketSpec, Engine } from "@/lib/types";
import Dialog from "./Dialog";
import { IconBucket, IconCheck, IconDb, IconKey } from "./Icons";
import InfoTip from "./InfoTip";
import { OpSteps, OpStepsDetails, useOpProgress } from "./OpProgress";
import SecretBlock from "./SecretBlock";

const NAME_RE = /^[a-z][a-z0-9-]{1,31}$/;

export default function NewAppForm() {
  const [name, setName] = useState("");
  const [useDb, setUseDb] = useState(true);
  const [engine, setEngine] = useState<Engine>("postgres");
  const [privateBucket, setPrivateBucket] = useState(true);
  const [publicBucket, setPublicBucket] = useState(false);
  const [versioning, setVersioning] = useState(false);
  const [publicVersioning, setPublicVersioning] = useState(false);
  const [issueKey, setIssueKey] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AppCreated | null>(null);
  /** 진행 모달: 만드는 동안 단계별로 보여 주고, 끝나면 "접속 정보 보기"로 결과 화면에 넘어간다 */
  const [modal, setModal] = useState(false);
  const [created, setCreated] = useState<AppCreated | null>(null);
  const progress = useOpProgress();

  const valid = NAME_RE.test(name);
  const n = valid ? name : "앱이름";
  const db = n.replaceAll("-", "_");
  const useBucket = privateBucket || publicBucket;

  const plan = useMemo(() => {
    const p: { icon: React.ReactNode; title: string; detail: string }[] = [];
    if (useDb) p.push({ icon: <IconDb size={14} />, title: `${engine === "mysql" ? "MySQL" : "PostgreSQL"} 데이터베이스`, detail: `${db} · 소유자 계정 ${db}` });
    if (privateBucket) p.push({ icon: <IconBucket size={14} />, title: "비공개 버킷", detail: `${n}-files${versioning ? " · 버저닝" : ""}` });
    if (publicBucket) p.push({ icon: <IconBucket size={14} />, title: "공개 버킷", detail: `${n}-public · 누구나 읽기${publicVersioning ? " · 버저닝" : ""}` });
    if (useBucket && issueKey) p.push({ icon: <IconKey size={14} />, title: "액세스 키", detail: `${n}-app · 앱 버킷 읽기·쓰기` });
    return p;
  }, [useDb, engine, db, privateBucket, publicBucket, versioning, publicVersioning, useBucket, issueKey, n]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setBusy(true);
    setError(null);
    setCreated(null);
    setModal(true);
    try {
      setCreated(await progress.run((opId) => api.createApp({
        name,
        db_engine: useDb ? engine : null,
        buckets: [
          ...(privateBucket ? [{ suffix: "files", access: "private", versioning } satisfies BucketSpec] : []),
          ...(publicBucket ? [{ suffix: "public", access: "public", versioning: publicVersioning } satisfies BucketSpec] : []),
        ],
        issue_bucket_key: useBucket && issueKey,
        volume_quota_gb: null,
        volume_client: null,
      }, opId)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  if (result) {
    return (
      <section className="card card-pad stack" style={{ gap: 18, maxWidth: 720 }} aria-label="등록 결과">
        <div className="inline" style={{ gap: 12 }}>
          <span style={{ width: 36, height: 36, borderRadius: "50%", display: "grid", placeItems: "center", background: "var(--ok-bg)", color: "var(--ok)" }}><IconCheck /></span>
          <div><h2>{result.name} 을(를) 만들었어요</h2><div className="small muted">{result.created.length}개 리소스</div></div>
        </div>
        <ul className="small" style={{ margin: 0, paddingLeft: 18, color: "var(--text2)" }}>
          {result.created.map((c) => <li key={c}>{c}</li>)}
        </ul>
        {result.credentials.notes.map((x) => <div key={x} className="notice notice-warn">{x}</div>)}
        <SecretBlock env={result.credentials.env} />
        <OpStepsDetails steps={progress.steps} elapsed={progress.elapsed} />
        <div className="inline" style={{ justifyContent: "flex-end" }}>
          <Link href={`/apps/${result.name}`} className="btn btn-primary">앱으로 이동</Link>
        </div>
      </section>
    );
  }

  return (
    <div className="row" style={{ alignItems: "flex-start" }}>
      <form onSubmit={submit} className="card" style={{ flex: "3 1 520px", minWidth: 0 }}>
        <Section title="기본 정보">
          <label className="field">
            <span>앱 이름</span>
            <input type="text" value={name} onChange={(e) => setName(e.target.value.trim())} placeholder="my-app" autoComplete="off" autoFocus />
            {name && !valid && <span className="hint" style={{ color: "var(--danger)" }}>소문자로 시작, 소문자·숫자·하이픈 2~32자</span>}
          </label>
        </Section>

        <Section title="데이터베이스" toggle={{ checked: useDb, onChange: setUseDb }} info={
          <InfoTip label="PostgreSQL 과 MySQL 의 차이">
            <b>PostgreSQL</b> — 기능이 많고 데이터 규칙이 엄격해요. 앱이 둘 다 지원하면 이걸 고르세요.<br />
            <b>MySQL</b> — 앱이 MySQL 만 지원할 때 써요 (WordPress 등).
          </InfoTip>}>
          {useDb && (
            <div className="choices-2">
              <label className="choice"><input type="radio" name="engine" checked={engine === "postgres"} onChange={() => setEngine("postgres")} />
                <div className="choice-title">PostgreSQL 18</div></label>
              <label className="choice"><input type="radio" name="engine" checked={engine === "mysql"} onChange={() => setEngine("mysql")} />
                <div className="choice-title">MySQL 8.4</div></label>
            </div>
          )}
        </Section>

        <Section title="버킷">
          <div className="stack" style={{ gap: 10 }}>
            <BucketChoice checked={privateBucket} onChange={setPrivateBucket} versioning={versioning} onVersioning={setVersioning}
              title="비공개 버킷" name={`${n}-files`} desc="앱 내부 파일·업로드" />
            <BucketChoice checked={publicBucket} onChange={setPublicBucket} versioning={publicVersioning} onVersioning={setPublicVersioning}
              title="공개 버킷" name={`${n}-public`} desc="누구나 읽기 (이미지·정적 파일)"
              versionNote="이전 버전은 공개되지 않아요" />
            {useBucket && (
              <label className="inline" style={{ gap: 10, marginTop: 4 }}><input type="checkbox" checked={issueKey} onChange={(e) => setIssueKey(e.target.checked)} /> <span className="small" style={{ fontWeight: 600 }}>앱 전용 액세스 키 발급</span> <span className="hint">이 앱 버킷만 읽고 쓸 수 있어요</span></label>
            )}
            <span className="hint">공개 범위는 나중에 바꿀 수 없어요.</span>
          </div>
        </Section>

        <div className="dialog-foot" style={{ borderRadius: "0 0 var(--radius) var(--radius)" }}>
          <Link href="/" className="btn">취소</Link>
          <button type="submit" className="btn btn-primary" disabled={!valid || busy}>{busy ? "만드는 중…" : "앱 만들기"}</button>
        </div>
      </form>

      <aside className="card" style={{ flex: "2 1 300px", minWidth: 0, position: "sticky", top: 80 }} aria-label="만들어질 것">
        <div className="card-header" style={{ paddingBottom: 8 }}><div><h2>만들어질 것</h2></div></div>
        <div className="card-body stack" style={{ gap: 12 }}>
          {plan.length === 0 && <div className="small muted">선택한 리소스가 없어요.</div>}
          {plan.map((p) => (
            <div key={p.title} className="inline" style={{ gap: 12, flexWrap: "nowrap", alignItems: "flex-start" }}>
              <span style={{ width: 28, height: 28, borderRadius: 8, display: "grid", placeItems: "center", background: "var(--accent-soft)", color: "var(--accent-ink)", flexShrink: 0 }}>{p.icon}</span>
              <div style={{ minWidth: 0 }}><div className="small" style={{ fontWeight: 600 }}>{p.title}</div><div className="xs muted mono" style={{ wordBreak: "break-all" }}>{p.detail}</div></div>
            </div>
          ))}
        </div>
      </aside>

      {modal && (
        <Dialog open onClose={() => { if (!busy) setModal(false); }} busy={busy}
          title={busy ? `${name} 만드는 중` : created ? `${name} 을(를) 만들었어요` : "만들지 못했어요"}
          footer={busy ? <button type="button" className="btn btn-primary" disabled>만드는 중…</button>
            : created ? <button type="button" className="btn btn-primary" onClick={() => { setModal(false); setResult(created); }}>접속 정보 보기</button>
            : <button type="button" className="btn" onClick={() => setModal(false)}>닫기</button>}>
          <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} compact />
          {error && <div className="notice notice-danger" role="alert">{error}</div>}
        </Dialog>
      )}
    </div>
  );
}

function Section({ title, toggle, info, children }: {
  title: string; toggle?: { checked: boolean; onChange: (v: boolean) => void }; info?: React.ReactNode; children: React.ReactNode;
}) {
  return (
    <section style={{ padding: "20px 22px", borderBottom: "1px solid var(--line)" }} className="stack">
      <div className="inline" style={{ gap: 4 }}>
        {toggle ? (
          <label className="inline" style={{ gap: 10 }}><input type="checkbox" checked={toggle.checked} onChange={(e) => toggle.onChange(e.target.checked)} /><h3>{title}</h3></label>
        ) : <h3>{title}</h3>}
        {info}
      </div>
      {children}
    </section>
  );
}

/** 버킷 선택 카드. 버저닝은 같은 줄 오른쪽 (버킷을 고르면 나타남) — label 안에 label 을 넣을 수 없어 카드를 둘로 나눈다 */
function BucketChoice({ checked, onChange, versioning, onVersioning, title, name, desc, versionNote }: {
  checked: boolean; onChange: (v: boolean) => void; versioning: boolean; onVersioning: (v: boolean) => void;
  title: string; name: string; desc: string; versionNote?: string;
}) {
  return (
    <div className="choice-split">
      <label className="choice"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
        <div style={{ flex: 1 }}>
          <div className="choice-title">{title} <span className="mono muted xs" style={{ fontWeight: 400 }}>{name}</span></div>
          <div className="choice-desc">{desc}</div>
          {checked && versioning && (
            <div className="choice-desc" style={{ color: "var(--accent-ink)" }}>
              버저닝: 덮어쓰거나 지운 파일을 되살릴 수 있어요{versionNote ? ` · ${versionNote}` : ""}
            </div>
          )}
        </div></label>
      {checked && (
        <label className="choice-opt" title={`덮어쓰거나 지운 파일 되살리기${versionNote ? ` · ${versionNote}` : ""}`}>
          버저닝
          <input type="checkbox" role="switch" className="switch" checked={versioning} onChange={(e) => onVersioning(e.target.checked)} />
        </label>
      )}
    </div>
  );
}
