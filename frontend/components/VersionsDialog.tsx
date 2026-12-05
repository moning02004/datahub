"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { bytes, when } from "@/lib/format";
import type { ObjectVersion } from "@/lib/types";
import Dialog from "./Dialog";
import { IconDownload, IconEye, IconRefresh, IconTrash } from "./Icons";
import RowMenu from "./RowMenu";

const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));
const shortId = (v: string) => (v.length > 12 ? `${v.slice(0, 8)}…` : v);

/** 파일 하나의 버전 목록: 열기·내려받기, 이 버전으로 되돌리기, 버전 영구 삭제, (지워진 파일이면) 되살리기 */
export default function VersionsDialog({ app, bucket, objKey, onClose, onChanged }: {
  app: string; bucket: string; objKey: string; onClose: () => void; onChanged: () => void;
}) {
  const [list, setList] = useState<ObjectVersion[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ObjectVersion | null>(null); // 영구 삭제 확인
  const name = objKey.split("/").pop() ?? objKey;

  async function load() {
    try { setList(await api.objectVersions(app, bucket, objKey)); }
    catch (e) { setError(errText(e)); setList([]); }
  }
  useEffect(() => { void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(fn: () => Promise<void>, done: string) {
    setBusy(true); setError(null); setNotice(null);
    try { await fn(); setNotice(done); setConfirm(null); await load(); onChanged(); }
    catch (e) { setError(errText(e)); }
    finally { setBusy(false); }
  }

  async function open(v: ObjectVersion, inline: boolean) {
    setError(null);
    try {
      const { url } = await api.downloadUrl(app, bucket, objKey, inline, v.version_id);
      if (inline) window.open(url, "_blank", "noopener"); else window.location.href = url;
    } catch (e) { setError(errText(e)); }
  }

  const latest = list?.find((v) => v.latest);
  const deleted = !!latest?.delete_marker;

  return (
    <Dialog open onClose={() => !busy && onClose()} busy={busy} wide title={`이전 버전 · ${name}`}
      description={<span className="mono">{objKey}</span>}
      footer={<>
        {deleted && <button type="button" className="btn" disabled={busy}
          onClick={() => act(() => api.undeleteObject(app, bucket, objKey), "파일을 되살렸어요.")}>되살리기</button>}
        <button type="button" className="btn btn-primary" onClick={onClose} disabled={busy}>닫기</button>
      </>}>
      {deleted && <div className="notice notice-warn">지워진 파일이에요. 되살리면 지우기 바로 전 버전이 다시 보여요.</div>}
      {notice && <div className="notice notice-ok">{notice}</div>}
      {confirm && (
        <div className="notice notice-danger stack" style={{ gap: 10 }}>
          <span>{confirm.delete_marker ? "지운 기록" : "버전"} <span className="mono">{shortId(confirm.version_id)}</span> ({when(confirm.last_modified, true)}) 을(를) 영구히 지울까요? 되돌릴 수 없어요.</span>
          <div className="inline" style={{ gap: 8 }}>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setConfirm(null)}>취소</button>
            <button type="button" className="btn btn-danger btn-sm" disabled={busy}
              onClick={() => act(() => api.deleteVersion(app, bucket, objKey, confirm.version_id), "버전을 지웠어요.")}>{busy ? "지우는 중…" : "영구 삭제"}</button>
          </div>
        </div>
      )}
      {list === null ? <div className="small muted">불러오는 중…</div> : list.length === 0 ? (
        <div className="small muted">버전이 없어요.</div>
      ) : (
        <div className="table-wrap" style={{ margin: "0 -4px" }}>
          <table>
            <thead><tr><th>버전</th><th>상태</th><th className="t-right">크기</th><th>날짜</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
            <tbody>
              {list.map((v) => (
                <tr key={v.version_id}>
                  <td className="mono small" title={v.version_id}>{shortId(v.version_id)}</td>
                  <td>
                    {v.latest && !v.delete_marker && <span className="badge badge-ok">현재</span>}
                    {v.delete_marker && <span className="badge badge-warn">지움</span>}
                    {!v.latest && !v.delete_marker && <span className="small muted">이전</span>}
                  </td>
                  <td className="t-right num">{v.delete_marker ? "—" : bytes(v.size)}</td>
                  <td className="small muted num">{when(v.last_modified, true)}</td>
                  <td className="actions">
                    <RowMenu label={`버전 ${shortId(v.version_id)} 작업`} items={[
                      !v.delete_marker && { label: "브라우저에서 열기", icon: <IconEye size={15} />, onSelect: () => open(v, true) },
                      !v.delete_marker && { label: "내려받기", icon: <IconDownload size={15} />, onSelect: () => open(v, false) },
                      !v.delete_marker && !v.latest && { label: "이 버전으로 되돌리기", icon: <IconRefresh size={15} />,
                        onSelect: () => act(() => api.restoreVersion(app, bucket, objKey, v.version_id), `${when(v.last_modified, true)} 버전으로 되돌렸어요. 바꾸기 전 버전도 남아 있어요.`) },
                      !v.delete_marker && "divider",
                      { label: v.delete_marker ? "지운 기록 삭제 (되살리기)" : "이 버전 영구 삭제", icon: v.delete_marker ? <IconRefresh size={15} /> : <IconTrash size={15} />,
                        danger: !v.delete_marker, onSelect: () => (v.delete_marker
                          ? act(() => api.deleteVersion(app, bucket, objKey, v.version_id), "지운 기록을 없앴어요.")
                          : setConfirm(v)) },
                    ]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {error && <div className="notice notice-danger" role="alert">{error}</div>}
    </Dialog>
  );
}
