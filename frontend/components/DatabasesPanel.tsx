"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { engineLabel, measured } from "@/lib/format";
import type { AppDatabase, Engine } from "@/lib/types";
import Dialog from "./Dialog";
import { IconCopy, IconDb, IconLink, IconPlus, IconUpload } from "./Icons";
import { OpSteps, useOpProgress } from "./OpProgress";
import { RestoreDialog, RestoreStatus, type Stage, useRestoreJobs } from "./RestoreDialog";
import RowMenu from "./RowMenu";

const SUFFIX_RE = /^[a-z][a-z0-9_]{0,15}$/;
const stageDb = (s: Stage) => (s.kind === "uploading" ? s.db : s.kind === "job" ? s.job.database : null);
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

/** 앱의 데이터베이스 목록. 엔진은 앱의 엔진 그대로 (DB 추가 때 고르지 않는다). */
export default function DatabasesPanel({ app, engine, owner, databases, publicHost }: {
  app: string; engine: Engine; owner: string; databases: AppDatabase[]; publicHost: { host: string; port: number };
}) {
  const router = useRouter();
  const restore = useRestoreJobs(app);
  const [restoreDb, setRestoreDb] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [suffix, setSuffix] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const progress = useOpProgress();
  const base = app.replaceAll("-", "_");
  const valid = SUFFIX_RE.test(suffix);
  const url = (db: string) => engine === "postgres"
    ? `postgres://${owner}@${publicHost.host}:${publicHost.port}/${db}`
    : `mysql://${owner}@${publicHost.host}:${publicHost.port}/${db}`;

  async function add() {
    setBusy(true);
    setError(null);
    try {
      await progress.run((opId) => api.addDatabase(app, suffix, opId));
      setDone(true);
      progress.refreshPage(router); // 목록은 뒤에서 갱신, 대화상자는 단계를 보여 준 채로 둔다
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  const openAdd = () => { setSuffix(""); setError(null); setDone(false); progress.reset(); setAdding(true); };

  return (
    <section className="card" style={{ overflow: "hidden" }} aria-label="데이터베이스">
      <div className="card-header">
        <div><h2>데이터베이스</h2><p>{engineLabel(engine)} · 소유자 계정 <span className="mono">{owner}</span> 이(가) 모든 DB를 소유해요.</p></div>
        <button type="button" className="btn btn-primary btn-sm" onClick={openAdd}><IconPlus size={14} /> 데이터베이스 추가</button>
      </div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>이름</th><th>덤프</th><th className="t-right">크기</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
          <tbody>
            {databases.map((d) => {
              const job = restore.last[d.name];
              return (
                <tr key={d.name}>
                  <td>
                    <span className="inline" style={{ gap: 8 }}>
                      <span className="muted"><IconDb size={14} /></span>
                      <span className="mono" style={{ fontWeight: 600 }}>{d.name}</span>
                      {d.primary && <span className="badge">기본</span>}
                    </span>
                  </td>
                  <td className="small muted" suppressHydrationWarning>{job ? <RestoreStatus job={job} /> : "—"}</td>
                  <td className="t-right num">{measured(d.bytes)}</td>
                  <td className="actions">
                    <RowMenu label={`${d.name} 작업`} items={[
                      { label: "덤프 가져오기", icon: <IconUpload size={15} />, onSelect: () => setRestoreDb(d.name) },
                      { label: "DB 이름 복사", icon: <IconCopy size={15} />, copy: d.name },
                      { label: "접속 주소 복사 (비밀번호 제외)", icon: <IconLink size={15} />, copy: url(d.name) },
                    ]} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <Dialog open={adding} onClose={() => !busy && setAdding(false)} busy={busy} title="데이터베이스 추가"
        description={<>이 앱의 엔진인 <b>{engineLabel(engine)}</b> 으로 만들어요. 소유자 계정 <span className="mono">{owner}</span> 은(는) 같은 비밀번호로 바로 쓸 수 있어요.</>}
        footer={done ? (
          <button type="button" className="btn btn-primary" onClick={() => setAdding(false)}>닫기</button>
        ) : <>
          <button type="button" className="btn" onClick={() => setAdding(false)} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" disabled={!valid || busy} onClick={add}>{busy ? "만드는 중…" : "만들기"}</button>
        </>}>
        {done ? (
          <div className="notice notice-ok"><span><span className="mono">{base}_{suffix}</span> 을(를) 만들었어요.</span></div>
        ) : <>
          <label className="field">
            <span>이름</span>
            <div className="prefix-input"><span>{base}_</span><input type="text" value={suffix} onChange={(e) => setSuffix(e.target.value.trim())} placeholder="analytics, jobs…" autoComplete="off" autoFocus disabled={busy} /></div>
            <span className="hint" style={{ color: suffix && !valid ? "var(--danger)" : undefined }}>소문자로 시작, 소문자·숫자·밑줄 1~16자</span>
          </label>
          <div className="hint">다른 계정이 이 DB를 쓰려면 계정 카드에서 권한을 주세요.</div>
        </>}
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      {restoreDb && (
        <RestoreDialog app={app} engine={engine} db={restoreDb}
          stage={stageDb(restore.stage) === restoreDb ? restore.stage : { kind: "idle" }}
          setStage={restore.setStage} onClose={() => setRestoreDb(null)} onStarted={restore.remember}
          busyElsewhere={restore.runningDb && restore.runningDb !== restoreDb ? restore.runningDb : null} />
      )}
    </section>
  );
}
