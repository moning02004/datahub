"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ago } from "@/lib/format";
import type { AccessKey, Bucket, KeyCreated, Permission } from "@/lib/types";
import Dialog from "./Dialog";
import { IconCopy, IconKey, IconPlus, IconTrash } from "./Icons";
import { OpSteps, OpStepsDetails, useOpProgress } from "./OpProgress";
import RowMenu from "./RowMenu";
import SecretBlock from "./SecretBlock";

const LABEL_RE = /^[a-z0-9][a-z0-9-]{0,23}$/;
export const PERM: Record<string, { label: string; desc: string }> = {
  rw: { label: "읽기·쓰기", desc: "파일 올리기·내려받기·지우기" },
  ro: { label: "읽기 전용", desc: "내려받기·목록만 (CDN, 분석용)" },
  wo: { label: "쓰기 전용", desc: "올리기만 (로그·백업 수집용)" },
};
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Modal = { kind: "issue" } | { kind: "revoke"; key: AccessKey } | { kind: "secret"; key: KeyCreated } | null;

export default function KeysPanel({ app, keys, buckets }: { app: string; keys: AccessKey[]; buckets: Bucket[] }) {
  const router = useRouter();
  const [modal, setModal] = useState<Modal>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [label, setLabel] = useState("");
  const [perm, setPerm] = useState<Permission>("rw");
  const [picked, setPicked] = useState<string[]>([]);
  const progress = useOpProgress();

  const [done, setDone] = useState<string | null>(null); // 회수 끝 안내 (대화상자는 진행 단계를 보여 준 채로 둔다)
  const close = () => { if (!busy) { setModal(null); setError(null); setDone(null); } };
  const open = () => {
    setLabel(keys.length ? "" : "app");
    setPerm("rw");
    setPicked(buckets.map((b) => b.name));
    progress.reset();
    setModal({ kind: "issue" });
  };
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const labelOk = LABEL_RE.test(label) && !keys.some((k) => k.name === `${app}-${label}`);

  return (
    <section className="card" style={{ overflow: "hidden" }} aria-label="액세스 키">
      <div className="card-header">
        <div><h2>액세스 키</h2><p>앱이 버킷에 접근할 때 쓰는 S3 키예요. 지정한 버킷에만 쓸 수 있어요.</p></div>
        <button type="button" className="btn btn-primary btn-sm" onClick={open} disabled={buckets.length === 0}
          title={buckets.length === 0 ? "먼저 버킷을 만드세요" : undefined}>
          <IconPlus size={14} /> 키 발급
        </button>
      </div>
      {keys.length === 0 ? (
        <div className="empty">
          <b>발급된 키가 없어요</b>
          {buckets.length === 0 ? "버킷 탭에서 버킷을 먼저 만드세요." : "키를 발급해 앱 설정에 넣으세요."}
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>이름</th><th>액세스 키 ID</th><th>권한</th><th>발급</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.access_key_id}>
                  <td style={{ fontWeight: 600 }}><span className="inline" style={{ gap: 8 }}><span className="muted"><IconKey size={14} /></span>{k.name}</span></td>
                  <td className="mono small">{k.access_key_id}</td>
                  <td><span className="badge">{PERM[k.permission]?.label ?? k.permission}</span></td>
                  <td className="small muted" suppressHydrationWarning>{ago(k.created_at)}</td>
                  <td className="actions">
                    <RowMenu label={`${k.name} 작업`} items={[
                      { label: "액세스 키 ID 복사", icon: <IconCopy size={15} />, copy: k.access_key_id },
                      "divider",
                      { label: "키 회수", icon: <IconTrash size={15} />, danger: true, onSelect: () => { progress.reset(); setError(null); setDone(null); setModal({ kind: "revoke", key: k }); } },
                    ]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Dialog open={modal?.kind === "issue"} onClose={close} busy={busy} title="액세스 키 발급"
        description="시크릿 키는 발급 직후 한 번만 보여드려요."
        footer={<>
          <button type="button" className="btn" onClick={close} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" disabled={!labelOk || picked.length === 0 || busy} onClick={() => run(async () => {
            const k = await progress.run((opId) => api.issueKey(app, { label, permission: perm, buckets: picked }, opId));
            setModal({ kind: "secret", key: k });
            progress.refreshPage(router);
          })}>{busy ? "발급 중…" : "발급"}</button>
        </>}>
        <label className="field">
          <span>이름</span>
          <div className="prefix-input"><span>{app}-</span><input type="text" value={label} onChange={(e) => setLabel(e.target.value.trim())} placeholder="app, cdn, backup…" autoComplete="off" /></div>
          {label && !labelOk && <span className="hint" style={{ color: "var(--danger)" }}>소문자·숫자·하이픈 1~24자, 같은 이름 불가</span>}
        </label>
        <div className="field">
          <span>권한</span>
          <div className="stack" style={{ gap: 8 }}>
            {(Object.keys(PERM) as Permission[]).map((p) => (
              <label key={p} className="choice" style={{ padding: "10px 14px" }}>
                <input type="radio" name="perm" checked={perm === p} onChange={() => setPerm(p)} />
                <div><span className="choice-title">{PERM[p].label}</span> <span className="choice-desc" style={{ display: "inline" }}>— {PERM[p].desc}</span></div>
              </label>
            ))}
          </div>
        </div>
        <div className="field">
          <span>버킷</span>
          <div className="stack" style={{ gap: 6 }}>
            {buckets.map((b) => (
              <label key={b.name} className="inline" style={{ gap: 10 }}>
                <input type="checkbox" checked={picked.includes(b.name)}
                  onChange={(e) => setPicked((cur) => (e.target.checked ? [...cur, b.name] : cur.filter((x) => x !== b.name)))} />
                <span className="mono small">{b.name}</span>
                <span className={`badge ${b.access === "public" ? "badge-warn" : ""}`}>{b.access === "public" ? "공개" : "비공개"}</span>
              </label>
            ))}
          </div>
          <span className="hint">나중에 만든 버킷은 포함되지 않아요. 필요하면 키를 새로 발급하세요.</span>
        </div>
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      <Dialog open={modal?.kind === "revoke"} onClose={close} busy={busy} title="액세스 키 회수"
        description={modal?.kind === "revoke" ? <><b>{modal.key.name}</b> (<span className="mono">{modal.key.access_key_id}</span>) 를 회수하면 이 키를 쓰는 앱은 바로 버킷에 접근할 수 없어요.</> : null}
        footer={done ? <button type="button" className="btn btn-primary" onClick={close}>닫기</button> : <>
          <button type="button" className="btn" onClick={close} disabled={busy}>취소</button>
          <button type="button" className="btn btn-danger" disabled={busy} onClick={() => modal?.kind === "revoke" && run(async () => {
            await progress.run((opId) => api.revokeKey(app, modal.key.access_key_id, opId));
            setDone(`${modal.key.name} 키를 회수했어요.`);
            progress.refreshPage(router);
          })}>{busy ? "회수 중…" : "회수"}</button>
        </>}>
        {done && <div className="notice notice-ok">{done}</div>}
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      <Dialog open={modal?.kind === "secret"} onClose={close} title="키를 발급했어요"
        footer={<button type="button" className="btn btn-primary" onClick={close}>확인했어요</button>}>
        {modal?.kind === "secret" && (
          <>
            <div className="small muted">{PERM[modal.key.permission].label} · {modal.key.buckets.join(", ")}</div>
            <SecretBlock env={modal.key.env} />
            <OpStepsDetails steps={progress.steps} elapsed={progress.elapsed} />
          </>
        )}
      </Dialog>
    </section>
  );
}
