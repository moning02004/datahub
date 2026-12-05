"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, api } from "@/lib/api";
import type { AppSettings, SettingsSaved } from "@/lib/types";
import { OpSteps, useOpProgress } from "./OpProgress";

const PRESETS = [7, 30, 90, 365];
const MAX_DAYS = 3650;

/** 설정 화면: 버저닝 버킷의 이전 버전 보관 일수. 저장하면 버저닝 버킷 전부에 규칙을 다시 넣는다 */
export default function SettingsForm({ initial }: { initial: AppSettings }) {
  const router = useRouter();
  const progress = useOpProgress();
  const [settings, setSettings] = useState(initial);
  const [days, setDays] = useState(String(initial.bucket_version_days));
  const [result, setResult] = useState<SettingsSaved | null>(null);
  const [error, setError] = useState<string | null>(null);

  const n = Number(days);
  const valid = days.trim() !== "" && Number.isInteger(n) && n >= 0 && n <= MAX_DAYS;
  const changed = valid && n !== settings.bucket_version_days;
  const busy = progress.running;
  /** 값을 바꾸면 지난 저장 결과는 지운다 (새 값의 결과로 오해하지 않게) */
  const pick = (v: string) => { setDays(v); setResult(null); setError(null); progress.reset(); };

  async function save() {
    if (!valid) return;
    setError(null); setResult(null);
    try {
      const r = await progress.run((opId) => api.saveSettings(n, opId));
      setResult(r); setSettings(r.settings); setDays(String(r.settings.bucket_version_days));
      router.refresh();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h2>버킷 버저닝</h2>
          <p>덮어쓰거나 지운 파일의 이전 버전을 며칠 동안 남길지 정해요. 지나면 RustFS 가 자동으로 지워요.</p>
        </div>
      </div>
      <div className="card-body" style={{ display: "grid", gap: 16, maxWidth: 560 }}>
        <label className="field">
          <span>이전 버전 보관 기간</span>
          <span className="inline" style={{ gap: 8 }}>
            <input type="number" inputMode="numeric" min={0} max={MAX_DAYS} step={1} value={days} disabled={busy}
              onChange={(e) => pick(e.target.value)} style={{ width: 120 }} aria-describedby="days-hint" />
            <span>일</span>
          </span>
          <span id="days-hint" className="hint" style={{ color: days && !valid ? "var(--danger)" : undefined }}>
            0 이면 계속 보관해요 (디스크가 계속 늘어요). 최대 {MAX_DAYS.toLocaleString()}일.
            {" "}저장한 값이 없을 때는 .env 값({settings.bucket_version_days_env}일)을 써요.
          </span>
        </label>
        <div className="inline" style={{ gap: 6, flexWrap: "wrap" }}>
          {PRESETS.map((p) => (
            <button key={p} type="button" className="btn btn-sm" aria-pressed={n === p} disabled={busy} onClick={() => pick(String(p))}>{p}일</button>
          ))}
          <button type="button" className="btn btn-sm" aria-pressed={days === "0"} disabled={busy} onClick={() => pick("0")}>계속 보관</button>
        </div>
        <div className="small muted">
          {settings.versioned_buckets > 0
            ? <>저장하면 버저닝이 켜진 버킷 {settings.versioned_buckets}개에 규칙을 바로 다시 넣어요. 같은 값으로 저장해도 다시 넣어요.</>
            : <>버저닝이 켜진 버킷이 아직 없어요. 앞으로 켜는 버킷에 이 값이 쓰여요.</>}
        </div>
        <div className="inline" style={{ gap: 8 }}>
          <button type="button" className="btn btn-primary" disabled={!valid || busy} onClick={save}>
            {busy ? "저장하는 중…" : changed || settings.versioned_buckets === 0 ? "저장" : "저장하고 다시 적용"}
          </button>
        </div>
        <OpSteps steps={progress.steps} running={busy} elapsed={progress.elapsed} />
        {result && result.failed.length === 0 && (
          <div className="notice notice-ok" role="status"><div>
            저장했어요{result.applied.length > 0 ? ` · 버킷 ${result.applied.length}개에 규칙을 다시 넣었어요` : ""}.
          </div></div>
        )}
        {result && result.failed.length > 0 && (
          <div className="notice notice-warn" role="alert"><div>
            설정은 저장했지만 버킷 {result.failed.length}개에 규칙을 넣지 못했어요: <span className="mono">{result.failed.join(", ")}</span>.
            {" "}다시 저장하거나 버킷 ⋮ &quot;보관 규칙 다시 적용&quot;을 눌러 주세요 (원인은 감사 로그에 있어요).
          </div></div>
        )}
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </div>
    </section>
  );
}
