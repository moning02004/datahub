"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ago } from "@/lib/format";
import type { AppDatabase, DbUser, DbUserSecret, Engine, GrantIn, GrantRole } from "@/lib/types";
import Dialog from "./Dialog";
import { IconCopy, IconPlus, IconRefresh, IconShield, IconTrash } from "./Icons";
import { OpSteps, OpStepsDetails, useOpProgress } from "./OpProgress";
import RowMenu from "./RowMenu";
import SecretBlock from "./SecretBlock";

const SUFFIX_RE = /^[a-z][a-z0-9_]{0,15}$/;
const ROLE: Record<string, string> = { owner: "소유자", readonly: "읽기", full: "전체" };
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Pick = Record<string, GrantRole | "none">;
type Modal =
  | { kind: "add" }
  | { kind: "grants"; user: DbUser }
  | { kind: "reset"; user: string }
  | { kind: "delete"; user: string }
  | { kind: "secret"; title: string; secret: DbUserSecret; steps: string }  // steps: 진행 과정 제목 (계정 추가·재발급)
  | null;

const toGrants = (p: Pick): GrantIn[] =>
  Object.entries(p).filter(([, r]) => r !== "none").map(([database, role]) => ({ database, role: role as GrantRole }));

export default function DbUsersPanel({ app, engine, db, databases, users }: {
  app: string; engine: Engine; db: string; databases: AppDatabase[]; users: DbUser[];
}) {
  const router = useRouter();
  const [modal, setModal] = useState<Modal>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suffix, setSuffix] = useState("ro");
  const [pick, setPick] = useState<Pick>({});
  const progress = useOpProgress();
  const [done, setDone] = useState<string | null>(null); // 끝난 작업 안내 (대화상자는 진행 단계를 보여 준 채로 둔다)

  const close = () => { if (!busy) { setModal(null); setError(null); setDone(null); } };
  // 대화상자를 열 때마다 이전 작업의 진행 단계·결과를 지운다
  const openModal = (m: Modal) => { progress.reset(); setError(null); setDone(null); setModal(m); };
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const openAdd = () => {
    setSuffix("ro");
    setPick(Object.fromEntries(databases.map((d) => [d.name, d.primary ? "readonly" : "none"])));
    openModal({ kind: "add" });
  };
  const openGrants = (u: DbUser) => {
    const cur = Object.fromEntries(u.grants.map((g) => [g.database, g.role]));
    setPick(Object.fromEntries(databases.map((d) => [d.name, (cur[d.name] as GrantRole | undefined) ?? "none"])));
    openModal({ kind: "grants", user: u });
  };

  const suffixOk = SUFFIX_RE.test(suffix) && `${db}_${suffix}`.length <= 32;
  const anyGrant = toGrants(pick).length > 0;

  const matrix = (
    <div className="field">
      <span>데이터베이스별 권한</span>
      <div>
        {databases.map((d) => (
          <div key={d.name} className="grant-row">
            <span className="mono small" style={{ fontWeight: 600 }}>{d.name}</span>
            <div className="seg" role="radiogroup" aria-label={`${d.name} 권한`}>
              {(["none", "readonly", "full"] as const).map((r) => (
                <label key={r}>
                  <input type="radio" name={`grant-${d.name}`} checked={pick[d.name] === r} onChange={() => setPick((p) => ({ ...p, [d.name]: r }))} />
                  {r === "none" ? "없음" : r === "readonly" ? "읽기 전용" : "전체"}
                </label>
              ))}
            </div>
          </div>
        ))}
      </div>
      <span className="hint">
        읽기 전용 = 조회만 (앞으로 만들 테이블 포함). 전체 = 읽기·쓰기·테이블 만들기.
        {engine === "postgres" ? " public 스키마가 대상이에요." : ""}
      </span>
    </div>
  );

  return (
    <section className="card" style={{ overflow: "hidden" }} aria-label="DB 계정">
      <div className="card-header">
        <div><h2>계정</h2><p>계정마다 데이터베이스별로 권한을 줄 수 있어요.</p></div>
        <button type="button" className="btn btn-primary btn-sm" onClick={openAdd}><IconPlus size={14} /> 계정 추가</button>
      </div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>계정</th><th>권한</th><th>접속 허용</th><th>만든 날</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.username}>
                <td>
                  <span className="mono" style={{ fontWeight: 600 }}>{u.username}</span>
                  {u.role === "owner" && <span className="badge badge-accent" style={{ marginLeft: 8 }}>소유자</span>}
                </td>
                <td style={{ whiteSpace: "normal" }}>
                  {u.role === "owner" ? <span className="small muted">모든 데이터베이스</span> : u.grants.length === 0 ? <span className="small muted">없음</span> : (
                    <span className="inline" style={{ gap: 6 }}>
                      {u.grants.map((g) => (
                        <span key={g.database} className={`badge ${g.role === "full" ? "badge-warn" : ""}`} title={`${g.database}: ${ROLE[g.role]}`}>
                          <span className="mono" style={{ fontWeight: 500 }}>{g.database}</span>
                          <span style={{ opacity: .55 }}>|</span>{ROLE[g.role]}
                        </span>
                      ))}
                    </span>
                  )}
                </td>
                <td className="small muted">{u.host_pattern ? <span className="mono">{u.host_pattern}</span> : "pg_hba 설정 따름"}</td>
                <td className="small muted" suppressHydrationWarning>{ago(u.created_at)}</td>
                <td className="actions">
                  <RowMenu label={`${u.username} 작업`} items={[
                    u.role !== "owner" && { label: "권한 변경", icon: <IconShield size={15} />, onSelect: () => openGrants(u) },
                    { label: "비밀번호 재발급", icon: <IconRefresh size={15} />, onSelect: () => openModal({ kind: "reset", user: u.username }) },
                    { label: "계정 이름 복사", icon: <IconCopy size={15} />, copy: u.username },
                    u.role !== "owner" && "divider",
                    u.role !== "owner" && { label: "계정 삭제", icon: <IconTrash size={15} />, danger: true, onSelect: () => openModal({ kind: "delete", user: u.username }) },
                  ]} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Dialog open={modal?.kind === "add"} onClose={close} busy={busy} title="계정 추가"
        description="비밀번호는 자동으로 만들어지고, 만든 직후 한 번만 보여드려요."
        footer={<>
          <button type="button" className="btn" onClick={close} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" disabled={!suffixOk || !anyGrant || busy} onClick={() => run(async () => {
            const s = await progress.run((opId) => api.addDbUser(app, suffix, toGrants(pick), opId));
            setModal({ kind: "secret", title: `${s.username} 계정을 만들었어요`, secret: s, steps: "만든 과정" });
            progress.refreshPage(router);
          })}>{busy ? "만드는 중…" : "만들기"}</button>
        </>}>
        <label className="field">
          <span>계정 이름</span>
          <div className="prefix-input"><span>{db}_</span><input type="text" value={suffix} onChange={(e) => setSuffix(e.target.value.trim())} autoComplete="off" disabled={busy} /></div>
          <span className="hint" style={{ color: suffix && !suffixOk ? "var(--danger)" : undefined }}>소문자로 시작, 소문자·숫자·밑줄. 전체 32자 이내</span>
        </label>
        {matrix}
        {!anyGrant && <div className="hint" style={{ color: "var(--danger)" }}>데이터베이스 하나 이상에 권한을 주세요.</div>}
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      <Dialog open={modal?.kind === "grants"} onClose={close} busy={busy} title="권한 변경"
        description={modal?.kind === "grants" ? <><b className="mono">{modal.user.username}</b> 의 데이터베이스별 권한이에요. "없음"으로 바꾸면 그 DB 접속 권한이 회수돼요.</> : null}
        footer={done ? <button type="button" className="btn btn-primary" onClick={close}>닫기</button> : <>
          <button type="button" className="btn" onClick={close} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => modal?.kind === "grants" && run(async () => {
            await progress.run((opId) => api.setGrants(app, modal.user.username, toGrants(pick), opId));
            setDone("권한을 바꿨어요.");
            progress.refreshPage(router);
          })}>{busy ? "바꾸는 중…" : "저장"}</button>
        </>}>
        {done ? <div className="notice notice-ok">{done}</div> : <>
          {matrix}
          {engine === "postgres" && <div className="hint">권한을 회수하면 이 계정이 그 DB에 만든 테이블은 소유자 계정({db})에게 넘어가요.</div>}
        </>}
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      <Dialog open={modal?.kind === "reset"} onClose={close} busy={busy} title="비밀번호 재발급"
        description={modal?.kind === "reset" ? <>새 비밀번호를 만들면 <b className="mono">{modal.user}</b> 의 기존 비밀번호는 바로 쓸 수 없게 돼요. 이 계정을 쓰는 앱 설정도 바꿔야 해요.</> : null}
        footer={<>
          <button type="button" className="btn" onClick={close} disabled={busy}>취소</button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => modal?.kind === "reset" && run(async () => {
            const s = await progress.run((opId) => api.resetDbPassword(app, modal.user, opId));
            setModal({ kind: "secret", title: "새 비밀번호를 만들었어요", secret: s, steps: "진행 과정" });
          })}>{busy ? "재발급 중…" : "재발급"}</button>
        </>}>
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      <Dialog open={modal?.kind === "delete"} onClose={close} busy={busy} title="계정 삭제"
        description={modal?.kind === "delete" ? <><b className="mono">{modal.user}</b> 계정을 지워요. 이 계정으로 접속 중인 프로그램은 더 이상 접속할 수 없어요.</> : null}
        footer={done ? <button type="button" className="btn btn-primary" onClick={close}>닫기</button> : <>
          <button type="button" className="btn" onClick={close} disabled={busy}>취소</button>
          <button type="button" className="btn btn-danger" disabled={busy} onClick={() => modal?.kind === "delete" && run(async () => {
            await progress.run((opId) => api.deleteDbUser(app, modal.user, opId));
            setDone(`${modal.user} 계정을 지웠어요.`);
            progress.refreshPage(router);
          })}>{busy ? "삭제 중…" : "삭제"}</button>
        </>}>
        {done ? <div className="notice notice-ok">{done}</div>
          : engine === "postgres" && <div className="hint">이 계정이 만든 테이블은 소유자 계정({db})에게 넘어가요.</div>}
        <OpSteps steps={progress.steps} running={progress.running} elapsed={progress.elapsed} />
        {error && <div className="notice notice-danger" role="alert">{error}</div>}
      </Dialog>

      <Dialog open={modal?.kind === "secret"} onClose={close} title={modal?.kind === "secret" ? modal.title : ""}
        footer={<button type="button" className="btn btn-primary" onClick={close}>확인했어요</button>}>
        {modal?.kind === "secret" && <SecretBlock env={modal.secret.env} />}
        {modal?.kind === "secret" && <OpStepsDetails steps={progress.steps} elapsed={progress.elapsed} title={modal.steps} />}
      </Dialog>
    </section>
  );
}
