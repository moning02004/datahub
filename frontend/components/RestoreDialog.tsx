"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, uploadRestore } from "@/lib/api";
import { ago, bytes } from "@/lib/format";
import type { Engine, RestoreJob, RestoreMode } from "@/lib/types";
import Dialog from "./Dialog";
import { IconUpload } from "./Icons";

const DUMP_CMD: Record<Engine, string> = {
  postgres: "pg_dump --no-owner --no-privileges <원본DB> | gzip > dump.sql.gz",
  mysql: "mysqldump --single-transaction --routines --triggers --set-gtid-purged=OFF <원본DB> | gzip > dump.sql.gz",
};
const MODE_HELP: Record<Engine, Record<RestoreMode, string>> = {
  postgres: {
    append: "지금 DB에 더해요. 한 트랜잭션이라 실패하면 아무것도 바뀌지 않아요.",
    replace: "빈 임시 DB에 복원한 뒤 성공하면 바꿔 끼워요. 실패하면 기존 DB 그대로. 앱 접속은 잠깐 끊겨요.",
  },
  mysql: {
    append: "지금 DB에 더해요. 실패하면 그 전까지 들어간 내용은 남아요.",
    replace: "임시 DB에서 끝까지 들어가는지 먼저 확인한 뒤, 기존 DB를 비우고 다시 적용해요.",
  },
};

export type Stage = { kind: "idle" } | { kind: "uploading"; db: string; loaded: number; total: number } | { kind: "job"; job: RestoreJob };

/**
 * 앱의 덤프 복원 상태: 진행 중인 작업(앱당 하나)과 DB별 마지막 작업.
 * 진행 중이면 1초마다 폴링한다 (대화상자를 닫아도 계속).
 */
export function useRestoreJobs(app: string) {
  const router = useRouter();
  const [stage, setStage] = useState<Stage>({ kind: "idle" });
  const [last, setLast] = useState<Record<string, RestoreJob>>({});
  const remember = (j: RestoreJob) => setLast((cur) => ({ ...cur, [j.database]: j }));

  useEffect(() => {
    api.appRestores(app).then((jobs) => {
      const byDb: Record<string, RestoreJob> = {};
      for (const j of [...jobs].reverse()) byDb[j.database] = j;  // 최신이 앞 → 뒤집어서 덮어쓰기
      setLast(byDb);
      const running = jobs.find((j) => j.status === "running");
      if (running) setStage({ kind: "job", job: running });
    }).catch(() => {});
  }, [app]);

  const jobId = stage.kind === "job" && stage.job.status === "running" ? stage.job.id : null;
  useEffect(() => {
    if (!jobId) return;
    let stop = false;
    const tick = async () => {
      try {
        const j = await api.restoreJob(jobId);
        if (stop) return;
        setStage({ kind: "job", job: j });
        remember(j);
        if (j.status !== "running") { if (j.status === "ok") router.refresh(); return; }
      } catch (e) {
        if (stop) return;
        if (e instanceof ApiError && e.status === 404) { setStage({ kind: "idle" }); return; }
      }
      setTimeout(tick, 1000);
    };
    const t = setTimeout(tick, 600);
    return () => { stop = true; clearTimeout(t); };
  }, [jobId, router]);

  const runningDb = stage.kind === "uploading" ? stage.db : stage.kind === "job" && stage.job.status === "running" ? stage.job.database : null;
  return { stage, setStage, last, remember, runningDb };
}

/** 표에 보여줄 한 줄 상태 */
export function RestoreStatus({ job }: { job: RestoreJob }) {
  if (job.status === "running") return <span style={{ color: "var(--accent-ink)", fontWeight: 600 }}>복원 중 · {job.phase}</span>;
  return (
    <span>
      <span style={{ color: job.status === "ok" ? "var(--ok)" : "var(--danger)", fontWeight: 600 }}>{job.status === "ok" ? "복원 성공" : "복원 실패"}</span>
      {" · "}{ago(job.finished_at ?? job.started_at)}
    </span>
  );
}

export function RestoreDialog({ app, engine, db, stage, setStage, onClose, onStarted, busyElsewhere }: {
  app: string; engine: Engine; db: string; stage: Stage; setStage: (s: Stage) => void;
  onClose: () => void; onStarted: (j: RestoreJob) => void; busyElsewhere?: string | null;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<RestoreMode>("append");
  const [confirm, setConfirm] = useState("");
  const [drag, setDrag] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const job = stage.kind === "job" ? stage.job : null;
  const running = stage.kind === "uploading" || job?.status === "running";
  const showForm = !running && !(job && job.status !== "running" && !file);
  const canSubmit = !!file && !running && !busyElsewhere && (mode === "append" || confirm === app);

  async function submit() {
    if (!file || !canSubmit) return;
    setError(null);
    setStage({ kind: "uploading", db, loaded: 0, total: file.size });
    try {
      const j = await uploadRestore(app, file, { mode, confirm: mode === "replace" ? confirm : undefined, database: db },
        (loaded, total) => setStage({ kind: "uploading", db, loaded, total }));
      setStage({ kind: "job", job: j });
      onStarted(j);
      setFile(null);
      setConfirm("");
      setMode("append");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
      setStage({ kind: "idle" });
    }
  }

  const footer = showForm ? (
    <>
      <button type="button" className="btn" onClick={onClose}>취소</button>
      <button type="button" className={mode === "replace" ? "btn btn-danger" : "btn btn-primary"} disabled={!canSubmit} onClick={submit}>
        {mode === "replace" ? "업로드하고 교체" : "업로드하고 적용"}
      </button>
    </>
  ) : (
    <>
      {job && job.status !== "running" && <button type="button" className="btn" onClick={() => setStage({ kind: "idle" })}>다른 덤프 올리기</button>}
      <button type="button" className="btn btn-primary" onClick={onClose}>{running ? "닫기 (백그라운드에서 계속)" : "닫기"}</button>
    </>
  );

  return (
    <Dialog open onClose={onClose} wide title="덤프 가져오기" description={<>대상 DB: <span className="mono">{db}</span></>} footer={footer}>
      {showForm ? (
        <>
          <label
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) { setFile(f); setError(null); } }}
            style={{
              position: "relative", display: "flex", alignItems: "center", gap: 14, padding: "16px 18px", borderRadius: 10, cursor: "pointer",
              border: `1.5px dashed ${drag ? "var(--accent)" : "var(--line2)"}`, background: drag ? "var(--accent-soft)" : "var(--sunken)",
            }}
          >
            <input ref={inputRef} type="file" accept=".sql,.gz,application/sql,application/gzip" className="sr-only"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) { setFile(f); setError(null); } }} />
            <span style={{ color: "var(--accent-ink)" }}><IconUpload size={20} /></span>
            {file ? (
              <span style={{ minWidth: 0 }}><span className="mono" style={{ fontWeight: 600, wordBreak: "break-all" }}>{file.name}</span><br /><span className="xs muted">{bytes(file.size)} · 클릭해서 바꾸기</span></span>
            ) : (
              <span><span style={{ fontWeight: 600 }}>파일을 끌어다 놓거나 클릭해서 고르세요</span><br /><span className="xs muted">.sql 또는 .sql.gz (pg_dump 커스텀 형식 -Fc 는 안 돼요)</span></span>
            )}
          </label>

          <div className="field">
            <span>적용 방식</span>
            <div className="choices-2">
              <label className="choice"><input type="radio" name="restore-mode" checked={mode === "append"} onChange={() => setMode("append")} />
                <div><div className="choice-title">기존 DB에 추가</div><div className="choice-desc">{MODE_HELP[engine].append}</div></div></label>
              <label className="choice"><input type="radio" name="restore-mode" checked={mode === "replace"} onChange={() => setMode("replace")} />
                <div><div className="choice-title">비우고 교체</div><div className="choice-desc">{MODE_HELP[engine].replace}</div></div></label>
            </div>
          </div>

          {mode === "replace" && (
            <label className="field">
              <span>확인을 위해 앱 이름 <b className="mono">{app}</b> 을(를) 입력하세요</span>
              <input type="text" value={confirm} onChange={(e) => setConfirm(e.target.value.trim())} placeholder={app} autoComplete="off" />
            </label>
          )}

          <details>
            <summary className="small muted" style={{ cursor: "pointer" }}>덤프 만드는 법</summary>
            <pre className="code" style={{ marginTop: 8 }}>{DUMP_CMD[engine]}</pre>
            <div className="hint" style={{ marginTop: 6 }}>원래 서버의 소유자·권한·DEFINER 는 이 앱의 DB 계정으로 맞춰져요.{engine === "mysql" ? " --databases 옵션으로 만든 덤프는 안 돼요." : ""}</div>
          </details>
          {busyElsewhere && <div className="notice notice-warn">지금 <span className="mono">{busyElsewhere}</span> 에 복원 중이에요. 앱당 한 번에 하나씩 복원할 수 있어요.</div>}
          {error && <div className="notice notice-danger" role="alert" style={{ whiteSpace: "pre-wrap" }}>{error}</div>}
        </>
      ) : stage.kind === "uploading" ? (
        <Progress label="업로드 중" value={stage.loaded} total={stage.total} />
      ) : job ? (
        <JobView job={job} />
      ) : null}
    </Dialog>
  );
}

function Progress({ label, value, total }: { label: string; value: number; total: number }) {
  const pct = total > 0 ? Math.min(100, Math.round((value / total) * 100)) : 0;
  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="between small"><span style={{ fontWeight: 600 }}>{label}</span><span className="muted num">{bytes(value)} / {bytes(total)} · {pct}%</span></div>
      <div className="progress" role="progressbar" aria-label={label} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><div style={{ width: `${pct}%` }} /></div>
    </div>
  );
}

function JobView({ job }: { job: RestoreJob }) {
  const skipped = Object.entries(job.skipped);
  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className="between small">
        <span className="mono" style={{ fontWeight: 600 }}>{job.filename}</span>
        <span className="muted">{job.mode === "replace" ? "비우고 교체" : "기존 DB에 추가"}</span>
      </div>
      {job.status === "running" && <Progress label={job.phase} value={job.bytes_read} total={job.size_bytes} />}
      <div className="grid-4" style={{ gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 10 }}>
        <div className="stat" style={{ padding: "12px 14px" }}><span className="stat-label">실행한 문장</span><span className="stat-value" style={{ fontSize: 20 }}>{job.statements.toLocaleString()}</span></div>
        <div className="stat" style={{ padding: "12px 14px" }}><span className="stat-label">COPY 행</span><span className="stat-value" style={{ fontSize: 20 }}>{job.copy_rows.toLocaleString()}</span></div>
      </div>
      {job.status === "ok" && <div className="notice notice-ok" role="status">복원을 마쳤어요.</div>}
      {job.status === "failed" && (
        <div className="notice notice-danger" role="alert" style={{ flexDirection: "column", gap: 6 }}>
          <b>복원하지 못했어요</b>
          <pre className="mono" style={{ margin: 0, whiteSpace: "pre-wrap", wordBreak: "break-word", fontSize: 12 }}>{job.error}</pre>
        </div>
      )}
      {job.notes.map((n) => <div key={n} className="notice notice-warn">{n}</div>)}
      {skipped.length > 0 && (
        <div className="small">
          <div className="label" style={{ marginBottom: 4 }}>건너뛰거나 고친 문장</div>
          {skipped.map(([k, v]) => <div key={k} className="between" style={{ padding: "4px 0", borderTop: "1px solid var(--line)" }}><span className="mono xs">{k}</span><span className="muted num">{v}</span></div>)}
        </div>
      )}
    </div>
  );
}
