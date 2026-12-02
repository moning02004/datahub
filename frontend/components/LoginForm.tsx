"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";

export default function LoginForm() {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login(username, password);
      window.location.href = "/";
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "로그인할 수 없어요. 잠시 뒤 다시 시도하세요.");
      setBusy(false);
    }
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
