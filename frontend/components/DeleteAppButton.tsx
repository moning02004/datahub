"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError, api } from "@/lib/api";
import { bytes, engineLabel } from "@/lib/format";
import type { AppDeleted, AppDetail } from "@/lib/types";
import Dialog from "./Dialog";
import { IconTrash } from "./Icons";
import { OpSteps, useOpProgress } from "./OpProgress";

/** 앱 상세 머리의 "앱 삭제" 버튼 + 확인 대화상자 */
export default function DeleteAppButton({ app }: { app: AppDetail }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="btn btn-danger-ghost" onClick={() => setOpen(true)}><IconTrash size={15} /> 앱 삭제</button>
      {open && <DeleteAppDialog app={app} onClose={() => setOpen(false)} />}
    </>
  );
}

const size = (n: number | null) => (n === null ? "크기 모름" : bytes(n));

function DeleteAppDialog({ app, onClose }: { app: AppDetail; onClose: () => void }) {
  const router = useRouter();
  const progress = useOpProgress();
  const [result, setResult] = useState<AppDeleted | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = progress.running;
  const done = result?.app_deleted === true;

  const dbs = app.db_engine ? app.databases : [];
  const unknown = dbs.some((d) => d.bytes === null) || app.buckets.some((b) => b.bytes === null);
  const hasData = unknown || dbs.some((d) => (d.bytes ?? 0) > 0) || app.buckets.some((b) => (b.bytes ?? 0) > 0 || (b.objects ?? 0) > 0);

  async function remove() {
    setError(null); setResult(null);
    try {
      setResult(await progress.run((opId) => api.deleteApp(app.name, opId)));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }
  function close() {
    if (busy) return;
    onClose();
    if (done) { router.push("/"); router.refresh(); } else if (result) router.refresh();
  }

  return (
    <Dialog open onClose={close} busy={busy} title="앱 삭제"
      description={<><span className="mono">{app.name}</span> 앱과 딸린 리소스를 모두 지워요.</>}
      footer={done
        ? <button type="button" className="btn btn-primary" onClick={close}>닫기</button>
        : <>
          <button type="button" className="btn" onClick={close} disabled={busy}>{result ? "닫기" : "아니요"}</button>
          <button type="button" className="btn btn-danger" onClick={remove} disabled={busy}>
            {busy ? "삭제하는 중…" : result ? "남은 것 다시 삭제" : "예, 삭제"}
          </button>
        </>}>
      {!result && !busy && (
        <>
          <ul className="small" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
            {dbs.map((d) => (
              <li key={d.name}>데이터베이스 <span className="mono">{d.name}</span> <span className="muted">· {engineLabel(app.db_engine!)} · {size(d.bytes)}</span></li>
            ))}
            {app.buckets.map((b) => (
              <li key={b.name}>버킷 <span className="mono">{b.name}</span>{" "}
                <span className="muted">· 파일 {b.objects === null ? "?" : b.objects.toLocaleString()}개 · {size(b.bytes)}{b.versioning ? " (이전 버전 포함)" : ""}</span></li>
            ))}
            {app.db_users.length > 0 && <li>DB 계정 {app.db_users.length}개</li>}
            {app.access_keys.length > 0 && <li>액세스 키 {app.access_keys.length}개 <span className="muted">· 바로 쓸 수 없게 돼요</span></li>}
            {dbs.length === 0 && app.buckets.length === 0 && app.db_users.length === 0 && app.access_keys.length === 0 && <li>딸린 리소스가 없어요. 앱 기록만 지워요.</li>}
          </ul>
          <div className="notice notice-danger" role="alert"><div>
            {hasData
              ? <><b>데이터베이스의 데이터와 버킷의 파일{app.buckets.some((b) => b.versioning) ? "(이전 버전 포함)" : ""}도 함께 삭제돼요.</b> 삭제하면 복구할 수 없어요.</>
              : <>삭제하면 복구할 수 없어요.</>}
            {unknown && <> 크기를 재지 못한 리소스가 있어요. 비어 있지 않을 수 있어요.</>}
          </div></div>
          <div style={{ fontWeight: 600 }}>정말 삭제할까요?</div>
        </>
      )}
      <OpSteps steps={progress.steps} running={busy} elapsed={progress.elapsed} />
      {done && <div className="notice notice-ok" role="status"><div><span className="mono">{app.name}</span> 앱을 삭제했어요.</div></div>}
      {result && !result.app_deleted && (
        <div className="notice notice-warn" role="alert"><div>
          일부를 지우지 못해 앱이 남아 있어요: <span className="mono">{result.failed.join(", ")}</span>.
          {" "}다시 삭제하면 남은 것만 다시 시도해요 (원인은 감사 로그에 있어요).
        </div></div>
      )}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}
