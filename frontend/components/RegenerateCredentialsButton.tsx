"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError, api } from "@/lib/api";
import type { AppDetail, Credentials } from "@/lib/types";
import Dialog from "./Dialog";
import { IconKey } from "./Icons";
import { OpSteps, OpStepsDetails, useOpProgress } from "./OpProgress";
import SecretBlock from "./SecretBlock";

/** 앱 상세 머리의 "접속 정보 다시 만들기" (최고관리자에게만 보인다, 서버도 owner 만 허용) */
export default function RegenerateCredentialsButton({ app }: { app: AppDetail }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="btn" onClick={() => setOpen(true)}><IconKey size={15} /> 접속 정보 다시 만들기</button>
      {open && <RegenerateDialog app={app} onClose={() => setOpen(false)} />}
    </>
  );
}

function RegenerateDialog({ app, onClose }: { app: AppDetail; onClose: () => void }) {
  const router = useRouter();
  const progress = useOpProgress();
  const [result, setResult] = useState<Credentials | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = progress.running;
  const owner = app.db_users.find((u) => u.role === "owner");
  const appKey = app.access_keys.find((k) => k.name === `${app.name}-app`);
  const nothing = !owner && app.buckets.length === 0;

  async function run() {
    setError(null);
    try {
      setResult(await progress.run((opId) => api.regenerateCredentials(app.name, opId)));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }
  function close() {
    if (busy) return;
    onClose();
    if (result || error) router.refresh();
  }

  return (
    <Dialog open onClose={close} busy={busy} wide={!!result} title="접속 정보 다시 만들기"
      description={<>앱을 등록할 때 받은 <span className="mono">{app.name}</span> 접속 정보를 새로 만들어요.</>}
      footer={result
        ? <button type="button" className="btn btn-primary" onClick={close}>닫기</button>
        : <>
          <button type="button" className="btn" onClick={close} disabled={busy}>아니요</button>
          <button type="button" className="btn btn-danger" onClick={run} disabled={busy || nothing}>
            {busy ? "만드는 중…" : "예, 다시 만들기"}
          </button>
        </>}>
      {!result && !busy && (
        <>
          <ul className="small" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
            {owner && <li>DB 계정 <span className="mono">{owner.username}</span> 비밀번호를 새로 만들어요</li>}
            {app.buckets.length > 0 && <li>앱 전용 액세스 키를 새로 발급하고{appKey ? <> 이전 키 <span className="mono">{appKey.access_key_id}</span>는 회수해요</> : null}</li>}
            {nothing && <li>다시 만들 접속 정보가 없어요 (데이터베이스·버킷이 없어요).</li>}
          </ul>
          {!nothing && (
            <div className="notice notice-danger" role="alert"><div>
              <b>이전 비밀번호와 키로는 바로 접속할 수 없게 돼요.</b> 앱 설정을 새 값으로 바꿀 때까지 앱이 DB·버킷에 접속하지 못해요.
            </div></div>
          )}
        </>
      )}
      {busy && <OpSteps steps={progress.steps} running elapsed={progress.elapsed} compact />}
      {result && (
        <>
          <SecretBlock env={result.env} />
          {result.notes.map((n) => <div key={n} className="notice notice-warn" role="alert">{n}</div>)}
          <OpStepsDetails steps={progress.steps} elapsed={progress.elapsed} title="다시 만든 과정" />
        </>
      )}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}
