"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { bytes, measured, when } from "@/lib/format";
import type { Bucket, BucketAccess, ObjectEntry, Presigned } from "@/lib/types";
import Dialog from "./Dialog";
import { IconCheck, IconCopy, IconFolder, IconGlobe, IconHistory, IconLink, IconLock, IconPlus } from "./Icons";
import { OpSteps, useOpProgress } from "./OpProgress";
import RowMenu from "./RowMenu";

const SUFFIX_RE = /^[a-z0-9]([a-z0-9-]{0,19}[a-z0-9])?$/;
const EXPIRY = [
  { label: "15분", sec: 15 * 60 },
  { label: "1시간", sec: 3600 },
  { label: "1일", sec: 24 * 3600 },
  { label: "7일 (최대)", sec: 7 * 24 * 3600 },
];
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Modal = { kind: "add" } | { kind: "presign"; bucket: string } | { kind: "versioning"; bucket: string; reapply: boolean; days: number | null } | null;

/** 버저닝 설명 (이전 버전 보관 기간) */
export const versionHint = (days: number | null | undefined) =>
  days ? `덮어쓰거나 지운 파일을 ${days}일 동안 되살릴 수 있어요` : "덮어쓰거나 지운 파일을 되살릴 수 있어요";

export default function BucketsPanel({ app, buckets }: { app: string; buckets: Bucket[] }) {
  const [modal, setModal] = useState<Modal>(null);
  const close = () => setModal(null);

  return (
    <section className="card" style={{ overflow: "hidden" }} aria-label="버킷">
      <div className="card-header">
        <div><h2>버킷</h2><p>버킷 이름을 누르면 파일을 보고 올릴 수 있어요.</p></div>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setModal({ kind: "add" })}><IconPlus size={14} /> 버킷 추가</button>
      </div>
      {buckets.length === 0 ? (
        <div className="empty"><b>버킷이 없어요</b>파일을 저장하려면 버킷을 만드세요.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>버킷</th><th>공개 범위</th><th className="t-right">크기</th><th className="t-right">파일</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
            <tbody>
              {buckets.map((b) => {
                const pub = b.access === "public";
                const files = `/apps/${app}/buckets/${b.name}`;
                return (
                  <tr key={b.name}>
                    <td>
                      <Link href={files} className="mono" style={{ fontWeight: 600 }}>{b.name}</Link>
                      {b.public_url && <div className="xs muted mono" style={{ marginTop: 2 }}>{b.public_url}/…</div>}
                    </td>
                    <td>
                      <span className={`badge ${pub ? "badge-warn" : ""}`}>{pub ? <IconGlobe size={12} /> : <IconLock size={12} />}{pub ? "공개 읽기" : "비공개"}</span>
                      {b.versioning && <span className="badge" style={{ marginLeft: 6 }} title={versionHint(b.version_days)}>버저닝</span>}
                    </td>
                    <td className="t-right num">{measured(b.bytes)}</td>
                    <td className="t-right num">{b.objects?.toLocaleString() ?? "—"}</td>
                    <td className="actions">
                      <RowMenu label={`${b.name} 작업`} items={[
                        { label: "파일 보기", icon: <IconFolder size={15} />, href: files },
                        !pub && { label: "임시 공개 링크 만들기", icon: <IconLink size={15} />, onSelect: () => setModal({ kind: "presign", bucket: b.name }) },
                        pub && !!b.public_url && { label: "공개 주소 복사", icon: <IconGlobe size={15} />, copy: `${b.public_url}/` },
                        { label: "버킷 이름 복사", icon: <IconCopy size={15} />, copy: b.name },
                        "divider",
                        b.versioning
                          ? { label: "보관 규칙 다시 적용", icon: <IconHistory size={15} />, onSelect: () => setModal({ kind: "versioning", bucket: b.name, reapply: true, days: b.version_days }) }
                          : { label: "버저닝 켜기", icon: <IconHistory size={15} />, onSelect: () => setModal({ kind: "versioning", bucket: b.name, reapply: false, days: null }) },
                      ]} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {modal?.kind === "add" && <AddBucketDialog app={app} onClose={close} />}
      {modal?.kind === "presign" && <PresignDialog app={app} bucket={modal.bucket} onClose={close} />}
      {modal?.kind === "versioning" && <VersioningDialog app={app} bucket={modal.bucket} reapply={modal.reapply} days={modal.days} onClose={close} />}
    </section>
  );
}

/** 버저닝 켜기, 또는 이미 켜진 버킷에 보관 규칙 다시 적용 (같은 API — 여러 번 해도 결과가 같다) */
function VersioningDialog({ app, bucket, reapply, days, onClose }: {
  app: string; bucket: string; reapply: boolean; days: number | null; onClose: () => void;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  if (reapply) {
    return (
      <Dialog open onClose={onClose} busy={busy} title="보관 규칙 다시 적용"
        description={<><span className="mono">{bucket}</span> 의 이전 버전 보관 규칙을 지금 설정에 맞춰 다시 넣어요.</>}
        footer={done
          ? <button type="button" className="btn btn-primary" onClick={onClose}>닫기</button>
          : <>
            <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={async () => {
              setBusy(true); setError(null);
              try { await api.enableVersioning(app, bucket); setDone(true); router.refresh(); }
              catch (e) { setError(errText(e)); }
              finally { setBusy(false); }
            }}>{busy ? "적용하는 중…" : "다시 적용"}</button>
          </>}>
        {done
          ? <div className="notice notice-ok" role="status">보관 규칙을 다시 넣었어요.</div>
          : <ul className="small" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
            {days
              ? <li>덮어쓰거나 지운 파일의 이전 버전을 <b>{days}일</b> 뒤 지워요.</li>
              : <li>보관 기간이 &quot;계속 보관&quot;이라 보관 규칙을 지워요. 이전 버전이 계속 쌓여요.</li>}
            <li>보관 기간은 <Link href="/settings">설정</Link>에서 바꿔요. 거기서 저장하면 모든 버저닝 버킷에 한꺼번에 적용돼요.</li>
            <li>이 버킷만 규칙 적용에 실패했거나, 예전에 버저닝을 켠 버킷일 때 쓰세요.</li>
            <li>파일과 이전 버전은 그대로예요. 규칙만 바뀌어요.</li>
          </ul>}
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>
    );
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="버저닝 켜기"
      description={<><span className="mono">{bucket}</span> 의 파일을 덮어쓰거나 지워도 이전 버전이 남아요.</>}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={async () => {
          setBusy(true); setError(null);
          try { await api.enableVersioning(app, bucket); onClose(); router.refresh(); }
          catch (e) { setError(errText(e)); }
          finally { setBusy(false); }
        }}>{busy ? "켜는 중…" : "켜기"}</button>
      </>}>
      <ul className="small" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
        <li>켠 뒤에는 끌 수 없어요 (S3 와 같아요).</li>
        <li>이전 버전도 디스크를 써요. 보관 기간이 지나면 자동으로 지워져요.</li>
        <li>켜기 전에 덮어쓰거나 지운 파일은 되살릴 수 없어요.</li>
      </ul>
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function AddBucketDialog({ app, onClose }: { app: string; onClose: () => void }) {
  const router = useRouter();
  const progress = useOpProgress();
  const [done, setDone] = useState(false);
  const [suffix, setSuffix] = useState("");
  const [access, setAccess] = useState<BucketAccess>("private");
  const [versioning, setVersioning] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = SUFFIX_RE.test(suffix) && !suffix.includes("--");

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await progress.run((opId) => api.addBucket(app, { suffix, access, versioning }, opId));
      setDone(true);
      progress.refreshPage(router); // 목록은 뒤에서 갱신, 대화상자는 단계를 보여 준 채로 둔다
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} busy={busy} title="버킷 추가"
      footer={done ? (
        <button type="button" className="btn btn-primary" onClick={onClose}>닫기</button>
      ) : <>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" className="btn btn-primary" disabled={!valid || busy} onClick={submit}>{busy ? "만드는 중…" : "만들기"}</button>
      </>}>
      {done ? (
        <div className="notice notice-ok"><span><span className="mono">{app}-{suffix}</span> 을(를) 만들었어요.</span></div>
      ) : <fieldset disabled={busy} style={{ border: 0, margin: 0, padding: 0, minWidth: 0, gap: 16 }} className="stack">
      <label className="field">
        <span>이름</span>
        <div className="prefix-input"><span>{app}-</span><input type="text" value={suffix} onChange={(e) => setSuffix(e.target.value.trim())} placeholder="media, backups…" autoComplete="off" autoFocus /></div>
        <span className="hint" style={{ color: suffix && !valid ? "var(--danger)" : undefined }}>소문자·숫자·하이픈 1~21자, 하이픈으로 시작·끝 불가</span>
      </label>
      <div className="field">
        <span>공개 범위</span>
        <span className="hint" style={{ marginTop: -2 }}>만든 뒤에는 바꿀 수 없어요. 둘 다 필요하면 버킷을 하나씩 만드세요.</span>
        <div className="choices-2">
          <label className="choice"><input type="radio" name="acc" checked={access === "private"} onChange={() => setAccess("private")} />
            <div><div className="choice-title">비공개</div><div className="choice-desc">키가 있는 앱만 접근. 필요할 때 임시 링크로 공개.</div></div></label>
          <label className="choice"><input type="radio" name="acc" checked={access === "public"} onChange={() => setAccess("public")} />
            <div><div className="choice-title">공개 읽기</div><div className="choice-desc">주소를 아는 누구나 읽기. 이미지·정적 파일용.</div></div></label>
        </div>
      </div>
      <label className="inline" style={{ gap: 10 }}><input type="checkbox" checked={versioning} onChange={(e) => setVersioning(e.target.checked)} /> 버저닝 <span className="hint">덮어쓰거나 지운 파일 되살리기{access === "public" ? " · 이전 버전은 공개되지 않아요" : ""}</span></label>
      </fieldset>}
      <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

export function PresignDialog({ app, bucket, onClose, initialKey = "" }: { app: string; bucket: string; onClose: () => void; initialKey?: string }) {
  const [key, setKey] = useState(initialKey);
  const [expires, setExpires] = useState(3600);
  const [download, setDownload] = useState(false);
  const [objects, setObjects] = useState<ObjectEntry[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Presigned | null>(null);
  const [copied, setCopied] = useState(false);
  const listId = `objects-${bucket}`;

  async function loadObjects() {
    if (objects) return;
    try { setObjects(await api.bucketObjects(app, bucket)); } catch { setObjects([]); }
  }

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    setCopied(false);
    try {
      setResult(await api.presign(app, bucket, { key, expires_seconds: expires, download }));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} busy={busy} wide title="임시 공개 링크"
      description={<>비공개 버킷 <span className="mono">{bucket}</span> 의 파일 하나를 정한 시간 동안만 공개해요.</>}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>닫기</button>
        <button type="button" className="btn btn-primary" disabled={!key || busy} onClick={submit}>{busy ? "만드는 중…" : "링크 만들기"}</button>
      </>}>
      <label className="field">
        <span>파일</span>
        <input type="text" list={listId} value={key} onFocus={loadObjects} onChange={(e) => setKey(e.target.value)} placeholder="uploads/report.pdf" autoComplete="off" autoFocus />
        <datalist id={listId}>{objects?.map((o) => <option key={o.key} value={o.key}>{bytes(o.size)}</option>)}</datalist>
        <span className="hint">{objects && objects.length === 0 ? "버킷이 비어 있어요." : "최근 파일 200개 중에서 고르거나 경로를 직접 입력하세요."}</span>
      </label>
      <div className="inline" style={{ gap: 16, alignItems: "flex-end" }}>
        <label className="field" style={{ width: 180 }}>
          <span>유효 시간</span>
          <select value={expires} onChange={(e) => setExpires(Number(e.target.value))}>
            {EXPIRY.map((x) => <option key={x.sec} value={x.sec}>{x.label}</option>)}
          </select>
        </label>
        <label className="inline" style={{ gap: 8, height: 40 }}><input type="checkbox" checked={download} onChange={(e) => setDownload(e.target.checked)} /> 열지 않고 내려받게</label>
      </div>
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
      {result && (
        <div className="stack" style={{ gap: 8 }}>
          <div style={{ display: "flex", gap: 8 }}>
            <input type="text" readOnly value={result.url} onFocus={(e) => e.currentTarget.select()} aria-label="임시 공개 링크" className="mono" style={{ fontSize: 12 }} />
            <button type="button" className="btn" onClick={() => { navigator.clipboard.writeText(result.url); setCopied(true); }}>
              {copied ? <><IconCheck size={14} /> 복사됨</> : <><IconCopy size={14} /> 복사</>}
            </button>
          </div>
          <div className="notice notice-accent">{when(result.expires_at)} 까지 열려요. 만료 전에는 회수할 수 없으니 필요한 만큼만 짧게 쓰세요.</div>
        </div>
      )}
    </Dialog>
  );
}
