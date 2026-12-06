"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError, api } from "@/lib/api";
import { ago } from "@/lib/format";
import type { ConsoleUser } from "@/lib/types";
import Dialog from "./Dialog";
import { IconPlus, IconTrash } from "./Icons";
import RowMenu from "./RowMenu";

const MIN = 12;
const USER_RE = /^[a-z][a-z0-9_.-]{1,31}$/;
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

/** 설정 화면: 콘솔 로그인 계정 (목록·추가·삭제) + 내 비밀번호 바꾸기 */
export default function AccountsCard({ users }: { users: ConsoleUser[] }) {
  const router = useRouter();
  const [modal, setModal] = useState<{ kind: "add" } | { kind: "password" } | { kind: "delete"; user: string } | null>(null);
  const close = () => setModal(null);
  return (
    <section className="card" style={{ overflow: "hidden" }}>
      <div className="card-header">
        <div><h2>계정</h2></div>
        <div className="inline" style={{ gap: 8 }}>
          <button type="button" className="btn btn-sm" onClick={() => setModal({ kind: "password" })}>내 비밀번호 바꾸기</button>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => setModal({ kind: "add" })}><IconPlus size={14} /> 계정 추가</button>
        </div>
      </div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>아이디</th><th>비밀번호 바꾼 때</th><th>만든 때</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.username}>
                <td><span className="mono" style={{ fontWeight: 600 }}>{u.username}</span>{u.me && <span className="badge" style={{ marginLeft: 8 }}>나</span>}</td>
                <td className="small muted" suppressHydrationWarning>{ago(u.password_changed_at)}</td>
                <td className="small muted" suppressHydrationWarning>{ago(u.created_at)}</td>
                <td className="actions">
                  {!u.me && users.length > 1 && (
                    <RowMenu items={[{ label: "삭제", icon: <IconTrash size={15} />, danger: true, onSelect: () => setModal({ kind: "delete", user: u.username }) }]} />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {modal?.kind === "add" && <AddUserDialog onClose={close} onDone={() => { close(); router.refresh(); }} />}
      {modal?.kind === "password" && <PasswordDialog onClose={close} />}
      {modal?.kind === "delete" && <DeleteUserDialog user={modal.user} onClose={close} onDone={() => { close(); router.refresh(); }} />}
    </section>
  );
}

function PasswordFields({ pw, setPw, again, setAgain, label = "새 비밀번호" }: {
  pw: string; setPw: (v: string) => void; again: string; setAgain: (v: string) => void; label?: string;
}) {
  return (
    <>
      <label className="field"><span>{label}</span>
        <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" />
        {pw && pw.length < MIN && <span className="hint" style={{ color: "var(--danger)" }}>{MIN}자 이상</span>}
      </label>
      <label className="field"><span>한 번 더</span>
        <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" />
        {again && again !== pw && <span className="hint" style={{ color: "var(--danger)" }}>위와 달라요</span>}
      </label>
    </>
  );
}

function AddUserDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ok = USER_RE.test(username) && pw.length >= MIN && pw === again;
  async function save() {
    setBusy(true); setError(null);
    try { await api.addUser(username, pw); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="계정 추가"
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={!ok || busy}>{busy ? "추가하는 중…" : "추가"}</button>
      </>}>
      <label className="field"><span>아이디</span>
        <input type="text" value={username} onChange={(e) => setUsername(e.target.value.trim())} autoComplete="off" autoFocus />
        {username && !USER_RE.test(username) && <span className="hint" style={{ color: "var(--danger)" }}>소문자로 시작, 소문자·숫자·밑줄·점·하이픈 2~32자</span>}
      </label>
      <PasswordFields pw={pw} setPw={setPw} again={again} setAgain={setAgain} label="비밀번호" />
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const [current, setCurrent] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ok = current.length > 0 && pw.length >= MIN && pw === again;
  async function save() {
    setBusy(true); setError(null);
    try { await api.changePassword(current, pw); setDone(true); router.refresh(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="내 비밀번호 바꾸기"
      footer={done
        ? <button type="button" className="btn btn-primary" onClick={onClose}>닫기</button>
        : <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={!ok || busy}>{busy ? "바꾸는 중…" : "바꾸기"}</button>
        </>}>
      {done
        ? <div className="notice notice-ok" role="status"><div>비밀번호를 바꿨어요. 다른 브라우저의 로그인은 끊겼어요.</div></div>
        : <>
          <label className="field"><span>현재 비밀번호</span>
            <input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" autoFocus />
          </label>
          <PasswordFields pw={pw} setPw={setPw} again={again} setAgain={setAgain} />
        </>}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function DeleteUserDialog({ user, onClose, onDone }: { user: string; onClose: () => void; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function remove() {
    setBusy(true); setError(null);
    try { await api.deleteUser(user); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="계정 삭제"
      description={<><span className="mono">{user}</span> 계정을 지우고, 그 계정의 로그인도 바로 끊어요.</>}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>아니요</button>
        <button type="button" className="btn btn-danger" onClick={remove} disabled={busy}>{busy ? "지우는 중…" : "예, 삭제"}</button>
      </>}>
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}
