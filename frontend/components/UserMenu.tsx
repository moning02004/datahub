"use client";

import { api } from "@/lib/api";
import { IconLogout } from "./Icons";

export default function UserMenu({ user }: { user: string }) {
  async function logout() {
    try { await api.logout(); } finally { window.location.href = "/login"; }
  }
  return (
    <div className="inline" style={{ gap: 8, marginLeft: 4 }}>
      <span className="avatar" title={user} aria-hidden="true">{user.slice(0, 1).toUpperCase()}</span>
      <span className="small" style={{ fontWeight: 600 }}>{user}</span>
      <button type="button" className="btn btn-ghost btn-icon" onClick={logout} aria-label="로그아웃" title="로그아웃"><IconLogout /></button>
    </div>
  );
}
