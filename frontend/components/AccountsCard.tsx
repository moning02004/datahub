"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError, api } from "@/lib/api";
import { ago } from "@/lib/format";
import type { ConsoleRole, ConsoleUser } from "@/lib/types";
import Dialog from "./Dialog";
import { IconKey, IconPlus, IconTrash, IconUser } from "./Icons";
import InfoTip from "./InfoTip";
import RowMenu from "./RowMenu";

const MIN = 12;
const USER_RE = /^[a-z][a-z0-9_.-]{1,31}$/;
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export const ROLE_LABEL: Record<ConsoleRole, string> = { owner: "최고관리자", admin: "중간관리자", viewer: "보기 전용" };
const ROLES: ConsoleRole[] = ["owner", "admin", "viewer"];

type Modal =
  | { kind: "add" }
  | { kind: "password"; user: ConsoleUser }
  | { kind: "name"; user: ConsoleUser }
  | { kind: "delete"; user: ConsoleUser };

/** 설정 화면: 콘솔 로그인 계정. 역할·추가·삭제·다른 계정 비밀번호는 최고관리자만, 내 이름·비밀번호는 누구나 */
export default function AccountsCard({ users }: { users: ConsoleUser[] }) {
  const router = useRouter();
  const [modal, setModal] = useState<Modal | null>(null);
  const [roleBusy, setRoleBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const me = users.find((u) => u.me);
  const owner = me?.role === "owner";
  const owners = users.filter((u) => u.role === "owner").length;
  const close = () => setModal(null);
  const done = () => { close(); router.refresh(); };

  async function changeRole(u: ConsoleUser, role: ConsoleRole) {
    setRoleBusy(u.username); setError(null);
    try { await api.setUserRole(u.username, role); router.refresh(); } catch (e) { setError(errText(e)); } finally { setRoleBusy(null); }
  }

  return (
    <section className="card" style={{ overflow: "hidden" }}>
      <div className="card-header">
        <div className="inline" style={{ gap: 4 }}>
          <h2>계정</h2>
          <InfoTip label="역할 설명">
            <b>최고관리자</b> — 모든 작업 + 계정·설정 관리<br />
            <b>중간관리자</b> — 앱·DB·버킷·키 만들기와 삭제<br />
            <b>보기 전용</b> — 보기만 (바꿀 수 없음)
          </InfoTip>
        </div>
        {owner && <button type="button" className="btn btn-sm btn-primary" onClick={() => setModal({ kind: "add" })}><IconPlus size={14} /> 계정 추가</button>}
      </div>
      {error && <div style={{ padding: "0 22px 12px" }}><div className="notice notice-danger" role="alert">{error}</div></div>}
      <div className="table-wrap">
        <table>
          <thead><tr><th>계정</th><th>이름</th><th>최근 로그인</th><th>역할</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
          <tbody>
            {users.map((u) => {
              // 마지막 최고관리자는 역할을 바꿀 수 없다 (서버도 막는다)
              const locked = !owner || roleBusy !== null || (u.role === "owner" && owners <= 1);
              return (
                <tr key={u.username}>
                  <td><span className="mono" style={{ fontWeight: 600 }}>{u.username}</span>{u.me && <span className="badge" style={{ marginLeft: 8 }}>나</span>}</td>
                  <td>{u.name ?? <span className="muted">—</span>}</td>
                  <td className="small muted" suppressHydrationWarning>{u.last_login_at ? ago(u.last_login_at) : "없음"}</td>
                  <td>
                    {owner ? (
                      <select className="select-sm" value={u.role} disabled={locked} aria-label={`${u.username} 역할`}
                        title={u.role === "owner" && owners <= 1 ? "마지막 최고관리자는 역할을 바꿀 수 없어요" : undefined}
                        onChange={(e) => changeRole(u, e.target.value as ConsoleRole)}>
                        {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                      </select>
                    ) : <span className="badge">{ROLE_LABEL[u.role]}</span>}
                  </td>
                  <td className="actions">
                    {(u.me || owner) && (
                      <RowMenu label={`${u.username} 작업`} items={[
                        { label: "비밀번호 변경", icon: <IconKey size={15} />, onSelect: () => setModal({ kind: "password", user: u }) },
                        (u.me ? me?.role !== "viewer" : owner) && { label: "이름 변경", icon: <IconUser size={15} />, onSelect: () => setModal({ kind: "name", user: u }) },
                        owner && !u.me && !(u.role === "owner" && owners <= 1) &&
                          { label: "삭제", icon: <IconTrash size={15} />, danger: true, onSelect: () => setModal({ kind: "delete", user: u }) },
                      ]} />
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {modal?.kind === "add" && <AddUserDialog onClose={close} onDone={done} />}
      {modal?.kind === "password" && (modal.user.me
        ? <MyPasswordDialog onClose={close} />
        : <ResetPasswordDialog user={modal.user.username} onClose={close} />)}
      {modal?.kind === "name" && <NameDialog user={modal.user} onClose={close} onDone={done} />}
      {modal?.kind === "delete" && <DeleteUserDialog user={modal.user.username} onClose={close} onDone={done} />}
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
  const [name, setName] = useState("");
  const [role, setRole] = useState<ConsoleRole>("admin");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ok = USER_RE.test(username) && username !== "me" && pw.length >= MIN && pw === again;
  async function save() {
    setBusy(true); setError(null);
    try { await api.addUser({ username, name, password: pw, role }); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="계정 추가"
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={!ok || busy}>{busy ? "추가하는 중…" : "추가"}</button>
      </>}>
      <label className="field"><span>계정 (로그인 아이디)</span>
        <input type="text" value={username} onChange={(e) => setUsername(e.target.value.trim())} autoComplete="off" autoFocus />
        {username && (!USER_RE.test(username) || username === "me") && <span className="hint" style={{ color: "var(--danger)" }}>소문자로 시작, 소문자·숫자·밑줄·점·하이픈 2~32자</span>}
      </label>
      <label className="field"><span>이름</span>
        <input type="text" value={name} onChange={(e) => setName(e.target.value)} maxLength={64} autoComplete="off" />
      </label>
      <label className="field"><span>역할</span>
        <select value={role} onChange={(e) => setRole(e.target.value as ConsoleRole)}>
          {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
        </select>
      </label>
      <PasswordFields pw={pw} setPw={setPw} again={again} setAgain={setAgain} label="비밀번호" />
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function MyPasswordDialog({ onClose }: { onClose: () => void }) {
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
    <Dialog open onClose={onClose} busy={busy} title="내 비밀번호 변경"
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

function ResetPasswordDialog({ user, onClose }: { user: string; onClose: () => void }) {
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ok = pw.length >= MIN && pw === again;
  async function save() {
    setBusy(true); setError(null);
    try { await api.resetPassword(user, pw); setDone(true); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title={`${user} 비밀번호 변경`}
      footer={done
        ? <button type="button" className="btn btn-primary" onClick={onClose}>닫기</button>
        : <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={!ok || busy}>{busy ? "바꾸는 중…" : "바꾸기"}</button>
        </>}>
      {done
        ? <div className="notice notice-ok" role="status"><div>비밀번호를 바꿨어요. 이 계정의 로그인은 모두 끊겼어요. 새 비밀번호를 직접 전해 주세요.</div></div>
        : <PasswordFields pw={pw} setPw={setPw} again={again} setAgain={setAgain} />}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function NameDialog({ user, onClose, onDone }: { user: ConsoleUser; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(user.name ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true); setError(null);
    try { await api.setUserName(user.username, name, user.me); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="이름 변경"
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={busy || name === (user.name ?? "")}>{busy ? "저장하는 중…" : "저장"}</button>
      </>}>
      <label className="field"><span>이름</span>
        <input type="text" value={name} onChange={(e) => setName(e.target.value)} maxLength={64} autoComplete="off" autoFocus placeholder={user.username} />
      </label>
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
