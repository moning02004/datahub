"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import { ago } from "@/lib/format";
import type { ConsoleRole, ConsoleUser, TotpSetup } from "@/lib/types";
import Dialog from "./Dialog";
import { IconCheck, IconCopy, IconKey, IconPlus, IconShield, IconTrash, IconUser } from "./Icons";
import InfoTip from "./InfoTip";
import RowMenu from "./RowMenu";
import Select from "./Select";

const MIN = 12;
const USER_RE = /^[a-z][a-z0-9_.-]{1,31}$/;
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export const ROLE_LABEL: Record<ConsoleRole, string> = { owner: "최고관리자", admin: "중간관리자", viewer: "보기 전용" };
const ROLES: ConsoleRole[] = ["owner", "admin", "viewer"];
const ROLE_OPTIONS = ROLES.map((r) => ({ value: r, label: ROLE_LABEL[r] }));

type Modal =
  | { kind: "add" }
  | { kind: "password"; user: ConsoleUser }
  | { kind: "name"; user: ConsoleUser }
  | { kind: "delete"; user: ConsoleUser }
  | { kind: "totp-on" } | { kind: "totp-off" } | { kind: "recovery" }
  | { kind: "totp-reset"; user: ConsoleUser };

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
          <thead><tr><th>계정</th><th>이름</th><th>최근 로그인</th><th>역할</th><th>2단계 인증</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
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
                      <Select size="sm" value={u.role} options={ROLE_OPTIONS} disabled={locked} label={`${u.username} 역할`}
                        title={u.role === "owner" && owners <= 1 ? "마지막 최고관리자는 역할을 바꿀 수 없어요" : undefined}
                        onChange={(r) => changeRole(u, r)} />
                    ) : <span className="badge">{ROLE_LABEL[u.role]}</span>}
                  </td>
                  <td>
                    {u.totp
                      ? <span className="badge badge-ok"><IconShield size={12} /> 켜짐</span>
                      : <span className="small muted">꺼짐</span>}
                    {u.me && u.totp && u.recovery_left <= 3 && <span className="small" style={{ color: "var(--warn)", marginLeft: 8 }}>복구 코드 {u.recovery_left}개 남음</span>}
                  </td>
                  <td className="actions">
                    {(u.me || owner) && (
                      <RowMenu label={`${u.username} 작업`} items={[
                        { label: "비밀번호 변경", icon: <IconKey size={15} />, onSelect: () => setModal({ kind: "password", user: u }) },
                        (u.me ? me?.role !== "viewer" : owner) && { label: "이름 변경", icon: <IconUser size={15} />, onSelect: () => setModal({ kind: "name", user: u }) },
                        u.me && !u.totp && { label: "2단계 인증 켜기", icon: <IconShield size={15} />, onSelect: () => setModal({ kind: "totp-on" }) },
                        u.me && u.totp && { label: "복구 코드 다시 만들기", icon: <IconKey size={15} />, onSelect: () => setModal({ kind: "recovery" }) },
                        u.me && u.totp && { label: "2단계 인증 끄기", icon: <IconShield size={15} />, danger: true, onSelect: () => setModal({ kind: "totp-off" }) },
                        owner && !u.me && u.totp && { label: "2단계 인증 초기화", icon: <IconShield size={15} />, danger: true, onSelect: () => setModal({ kind: "totp-reset", user: u }) },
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
      {modal?.kind === "totp-on" && <TotpEnableDialog onClose={done} />}
      {modal?.kind === "totp-off" && <TotpDisableDialog onClose={close} onDone={done} />}
      {modal?.kind === "recovery" && <RecoveryCodesDialog onClose={done} />}
      {modal?.kind === "totp-reset" && <TotpResetDialog user={modal.user.username} onClose={close} onDone={done} />}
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
      <div className="field"><span>역할</span>
        <Select value={role} options={ROLE_OPTIONS} onChange={setRole} label="역할" />
      </div>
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

/** 복구 코드 (한 번만 보여 준다) */
function RecoveryCodesView({ codes }: { codes: string[] }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="between">
        <span className="label">복구 코드</span>
        <button type="button" className="btn btn-sm" onClick={() => { navigator.clipboard.writeText(codes.join("\n")); setCopied(true); }}>
          {copied ? <><IconCheck size={14} /> 복사됨</> : <><IconCopy size={14} /> 복사</>}
        </button>
      </div>
      <pre className="code" style={{ columns: 2, columnGap: 24 }}>{codes.join("\n")}</pre>
      <div className="notice notice-warn">휴대폰을 잃었을 때 인증 앱 코드 대신 쓰는 코드예요. 하나씩 한 번만 쓸 수 있고, 이 창을 닫으면 다시 볼 수 없어요. 안전한 곳에 보관하세요.</div>
    </div>
  );
}

function TotpEnableDialog({ onClose }: { onClose: () => void }) {
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.totpSetup().then(setSetup, (e) => setError(errText(e))); }, []);
  async function enable() {
    if (!setup) return;
    setBusy(true); setError(null);
    try { setCodes((await api.totpEnable(setup.secret, code, password)).codes); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  const grouped = setup?.secret.match(/.{1,4}/g)?.join(" ") ?? "";
  return (
    <Dialog open onClose={onClose} busy={busy} title="2단계 인증 켜기"
      description={codes ? "2단계 인증을 켰어요. 다음 로그인부터 인증 앱 코드를 물어봐요." : "Google Authenticator, 1Password 같은 인증 앱으로 QR 코드를 찍으세요."}
      footer={codes
        ? <button type="button" className="btn btn-primary" onClick={onClose}>보관했어요</button>
        : <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" onClick={enable} disabled={busy || !setup || !/^\d{6}$/.test(code) || !password}>
            {busy ? "확인하는 중…" : "켜기"}
          </button>
        </>}>
      {codes ? <RecoveryCodesView codes={codes} /> : (
        <>
          <div className="inline" style={{ gap: 18, alignItems: "flex-start" }}>
            <div className="totp-qr" aria-label="인증 앱 등록 QR 코드" role="img"
              dangerouslySetInnerHTML={{ __html: setup?.qr_svg ?? "" }} />
            <div className="stack" style={{ gap: 6, minWidth: 0 }}>
              <span className="small muted">QR 을 찍을 수 없으면 직접 입력</span>
              <span className="mono small" style={{ wordBreak: "break-all" }}>{grouped || "…"}</span>
            </div>
          </div>
          <label className="field"><span>인증 앱에 보이는 6자리 코드</span>
            <input type="text" inputMode="numeric" value={code} autoComplete="one-time-code" className="mono"
              onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} style={{ letterSpacing: "0.3em" }} />
          </label>
          <label className="field"><span>현재 비밀번호</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </label>
        </>
      )}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function TotpDisableDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function disable() {
    setBusy(true); setError(null);
    try { await api.totpDisable(password); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="2단계 인증 끄기"
      description="끄면 비밀번호만으로 로그인돼요. 다른 곳의 내 로그인은 끊겨요."
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" className="btn btn-danger" onClick={disable} disabled={busy || !password}>{busy ? "끄는 중…" : "끄기"}</button>
      </>}>
      <label className="field"><span>현재 비밀번호</span>
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus />
      </label>
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function RecoveryCodesDialog({ onClose }: { onClose: () => void }) {
  const [password, setPassword] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function make() {
    setBusy(true); setError(null);
    try { setCodes((await api.newRecoveryCodes(password)).codes); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="복구 코드 다시 만들기"
      description={codes ? undefined : "새 코드 10개를 만들면 이전 복구 코드는 쓸 수 없어요."}
      footer={codes
        ? <button type="button" className="btn btn-primary" onClick={onClose}>보관했어요</button>
        : <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" onClick={make} disabled={busy || !password}>{busy ? "만드는 중…" : "만들기"}</button>
        </>}>
      {codes ? <RecoveryCodesView codes={codes} /> : (
        <label className="field"><span>현재 비밀번호</span>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus />
        </label>
      )}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}

function TotpResetDialog({ user, onClose, onDone }: { user: string; onClose: () => void; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function reset() {
    setBusy(true); setError(null);
    try { await api.resetTotp(user); onDone(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} busy={busy} title="2단계 인증 초기화"
      description={<><span className="mono">{user}</span> 계정의 2단계 인증을 끄고 그 계정의 로그인을 끊어요. 휴대폰을 잃었을 때 쓰세요.</>}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>아니요</button>
        <button type="button" className="btn btn-danger" onClick={reset} disabled={busy}>{busy ? "초기화하는 중…" : "예, 초기화"}</button>
      </>}>
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}
