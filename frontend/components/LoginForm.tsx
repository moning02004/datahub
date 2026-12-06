"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";

/** 로그인: 아이디·비밀번호 → (2단계 인증을 켠 계정이면) 인증 앱 코드 또는 복구 코드 */
export default function LoginForm() {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [ticket, setTicket] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fail = (err: unknown) => {
    setError(err instanceof ApiError ? err.message : "로그인할 수 없어요. 잠시 뒤 다시 시도하세요.");
    setBusy(false);
  };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const r = await api.login(username, password);
      if (r.mfa_required && r.ticket) { setTicket(r.ticket); setPassword(""); setBusy(false); return; }
      window.location.href = "/";
    } catch (err) { fail(err); }
  }

  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    if (!ticket) return;
    setBusy(true); setError(null);
    try {
      await api.loginMfa(ticket, code);
      window.location.href = "/";
    } catch (err) {
      if (err instanceof ApiError && err.message.includes("시간이 지났")) { setTicket(null); setCode(""); }
      fail(err);
    }
  }

  if (ticket) {
    const ready = recovery ? code.replace(/[^0-9a-z]/gi, "").length === 12 : /^\d{6}$/.test(code);
    return (
      <form onSubmit={submitCode} className="stack" style={{ gap: 16 }}>
        <label className="field">
          <span>{recovery ? "복구 코드" : "인증 앱 코드"}</span>
          {recovery
            ? <input key="r" type="text" value={code} onChange={(e) => setCode(e.target.value.trim())} autoComplete="off"
                placeholder="xxxxxx-xxxxxx" className="mono" autoFocus spellCheck={false} />
            : <input key="t" type="text" inputMode="numeric" value={code} autoComplete="one-time-code" placeholder="6자리 숫자"
                onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} className="mono" autoFocus
                style={{ letterSpacing: "0.3em", fontSize: 18 }} />}
        </label>
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
        <button type="submit" className="btn btn-primary btn-lg" disabled={busy || !ready}>{busy ? "확인 중…" : "확인"}</button>
        <div className="between small">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setRecovery((v) => !v); setCode(""); setError(null); }}>
            {recovery ? "인증 앱 코드로" : "복구 코드로 로그인"}
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setTicket(null); setCode(""); setError(null); setRecovery(false); }}>
            처음으로
          </button>
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={submit} className="stack" style={{ gap: 16 }}>
      <label className="field">
        <span>아이디</span>
        <input type="text" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required />
      </label>
      <label className="field">
        <span>비밀번호</span>
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required autoFocus />
      </label>
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
      <button type="submit" className="btn btn-primary btn-lg" disabled={busy || !password}>{busy ? "로그인 중…" : "로그인"}</button>
    </form>
  );
}
