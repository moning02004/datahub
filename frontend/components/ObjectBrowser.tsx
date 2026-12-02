"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { api, ApiError, uploadObject } from "@/lib/api";
import { bytes, when } from "@/lib/format";
import type { Browse, Bucket } from "@/lib/types";
import { PresignDialog } from "./BucketsPanel";
import Dialog from "./Dialog";
import { IconCheck, IconCopy, IconDownload, IconEye, IconFolder, IconGlobe, IconLink, IconTrash, IconUpload, IconX } from "./Icons";
import RowMenu from "./RowMenu";

const IMAGE_RE = /\.(png|jpe?g|gif|webp|avif|bmp|svg)$/i;
const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Up = { name: string; key: string; file: File; loaded: number; total: number; status: "wait" | "up" | "done" | "conflict" | "error"; error?: string };
type Modal = { kind: "preview"; key: string; url: string } | { kind: "delete"; key: string } | { kind: "presign"; key: string } | { kind: "folder" } | null;

export default function ObjectBrowser({ app, bucket, data, nextHref }: { app: string; bucket: Bucket; data: Browse; nextHref: string | null }) {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [filter, setFilter] = useState("");
  const [modal, setModal] = useState<Modal>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ups, setUps] = useState<Up[]>([]);
  const [drag, setDrag] = useState(false);
  const [folder, setFolder] = useState("");

  const prefix = data.prefix;
  const href = (p: string) => `/apps/${app}/buckets/${bucket.name}${p ? `?prefix=${encodeURIComponent(p)}` : ""}`;
  const base = (k: string) => k.slice(prefix.length);
  const f = filter.trim().toLowerCase();
  const folders = data.prefixes.filter((p) => !f || base(p).toLowerCase().includes(f));
  const files = data.objects.filter((o) => !f || base(o.key).toLowerCase().includes(f));
  const crumbs = prefix.split("/").filter(Boolean);

  async function open(key: string, inline: boolean) {
    setError(null);
    try {
      const { url } = await api.downloadUrl(app, bucket.name, key, inline);
      if (inline && IMAGE_RE.test(key)) setModal({ kind: "preview", key, url });
      else if (inline) window.open(url, "_blank", "noopener");
      else window.location.href = url;
    } catch (e) { setError(errText(e)); }
  }

  async function upload(list: Up[], overwrite = false) {
    for (const u of list) {
      setUps((cur) => cur.map((x) => (x.key === u.key ? { ...x, status: "up", error: undefined } : x)));
      try {
        await uploadObject(app, bucket.name, u.key, u.file, overwrite, (loaded, total) =>
          setUps((cur) => cur.map((x) => (x.key === u.key ? { ...x, loaded, total } : x))));
        setUps((cur) => cur.map((x) => (x.key === u.key ? { ...x, status: "done", loaded: x.total } : x)));
      } catch (e) {
        const conflict = e instanceof ApiError && e.status === 409;
        setUps((cur) => cur.map((x) => (x.key === u.key ? { ...x, status: conflict ? "conflict" : "error", error: errText(e) } : x)));
      }
    }
    router.refresh();
  }

  function pick(fl: FileList | null) {
    if (!fl || fl.length === 0) return;
    const list: Up[] = Array.from(fl).map((file) => ({ name: file.name, key: prefix + file.name, file, loaded: 0, total: file.size, status: "wait" }));
    setUps((cur) => [...cur.filter((x) => x.status === "up"), ...list]);
    void upload(list);
    if (inputRef.current) inputRef.current.value = "";
  }

  const isPublic = bucket.access === "public";

  return (
    <section
      className="card" style={{ overflow: "hidden", outline: drag ? "2px dashed var(--accent)" : undefined, outlineOffset: -2 }} aria-label="파일"
      onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrag(true); } }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDrag(false); }}
      onDrop={(e) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files); }}
    >
      <div className="card-header">
        <nav className="inline small" aria-label="경로" style={{ gap: 4 }}>
          <Link href={href("")} className="mono" style={{ fontWeight: 600, color: crumbs.length ? "var(--muted)" : "var(--text)" }}>{bucket.name}</Link>
          {crumbs.map((c, i) => {
            const p = crumbs.slice(0, i + 1).join("/") + "/";
            const last = i === crumbs.length - 1;
            return (
              <span key={p} className="inline" style={{ gap: 4 }}>
                <span className="muted">/</span>
                {last ? <span className="mono" style={{ fontWeight: 600 }}>{c}</span> : <Link href={href(p)} className="mono" style={{ color: "var(--muted)" }}>{c}</Link>}
              </span>
            );
          })}
        </nav>
        <div className="inline" style={{ gap: 8 }}>
          <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="이 폴더에서 찾기" style={{ width: 200, height: 32 }} aria-label="이 폴더에서 찾기" />
          <button type="button" className="btn btn-sm" onClick={() => { setFolder(""); setModal({ kind: "folder" }); }}>새 폴더</button>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => inputRef.current?.click()}><IconUpload size={14} /> 업로드</button>
          <input ref={inputRef} type="file" multiple className="sr-only" onChange={(e) => pick(e.target.files)} />
        </div>
      </div>

      {ups.length > 0 && (
        <div style={{ padding: "0 20px 14px" }} className="stack">
          {ups.map((u) => {
            const pct = u.total ? Math.round((u.loaded / u.total) * 100) : 0;
            return (
              <div key={u.key} className="inline small" style={{ gap: 10, flexWrap: "nowrap" }}>
                <span className="mono" style={{ flex: "1 1 auto", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{u.name}</span>
                {u.status === "up" && <div className="progress" style={{ width: 160, flexShrink: 0 }}><div style={{ width: `${pct}%` }} /></div>}
                {u.status === "done" && <span className="badge badge-ok"><IconCheck size={12} /> 올림</span>}
                {u.status === "wait" && <span className="muted">대기</span>}
                {u.status === "conflict" && (
                  <>
                    <span className="badge badge-warn">같은 이름이 있어요</span>
                    <button type="button" className="btn btn-sm" onClick={() => upload([u], true)}>덮어쓰기</button>
                  </>
                )}
                {u.status === "error" && <span className="badge badge-danger" title={u.error}>실패</span>}
                {u.status !== "up" && <button type="button" className="btn btn-ghost btn-icon btn-sm" aria-label="목록에서 지우기" onClick={() => setUps((cur) => cur.filter((x) => x.key !== u.key))}><IconX size={14} /></button>}
              </div>
            );
          })}
        </div>
      )}
      {error && <div className="notice notice-danger" role="alert" style={{ margin: "0 20px 14px" }}>{error}</div>}

      {folders.length === 0 && files.length === 0 ? (
        <div className="empty">
          <b>{f ? "찾는 파일이 없어요" : "비어 있어요"}</b>
          {f ? "다른 이름으로 찾아보세요." : "파일을 여기로 끌어다 놓거나 업로드를 누르세요."}
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>이름</th><th className="t-right">크기</th><th>수정</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
            <tbody>
              {folders.map((p) => (
                <tr key={p}>
                  <td><Link href={href(p)} className="inline" style={{ gap: 10, fontWeight: 600, color: "var(--text)" }}><FolderIcon />{base(p).replace(/\/$/, "")}</Link></td>
                  <td className="t-right muted">—</td><td className="muted">—</td>
                  <td className="actions">
                    <RowMenu label={`${base(p)} 작업`} items={[
                      { label: "열기", icon: <IconFolder size={15} />, href: href(p) },
                      { label: "경로 복사", icon: <IconCopy size={15} />, copy: p },
                    ]} />
                  </td>
                </tr>
              ))}
              {files.map((o) => (
                <tr key={o.key}>
                  <td>
                    <button type="button" className="inline" onClick={() => open(o.key, true)}
                      style={{ gap: 10, background: "none", border: 0, padding: 0, cursor: "pointer", color: "var(--text)", font: "inherit", textAlign: "left" }}>
                      <FileIcon image={IMAGE_RE.test(o.key)} />{base(o.key)}
                    </button>
                  </td>
                  <td className="t-right num">{bytes(o.size)}</td>
                  <td className="small muted">{when(o.last_modified)}</td>
                  <td className="actions">
                    <RowMenu label={`${base(o.key)} 작업`} items={[
                      { label: IMAGE_RE.test(o.key) ? "미리보기" : "브라우저에서 열기", icon: <IconEye size={15} />, onSelect: () => open(o.key, true) },
                      { label: "내려받기", icon: <IconDownload size={15} />, onSelect: () => open(o.key, false) },
                      isPublic
                        ? { label: "공개 주소 복사", icon: <IconGlobe size={15} />, copy: `${bucket.public_url}/${o.key.split("/").map(encodeURIComponent).join("/")}` }
                        : { label: "임시 공개 링크 만들기", icon: <IconLink size={15} />, onSelect: () => setModal({ kind: "presign", key: o.key }) },
                      { label: "경로 복사", icon: <IconCopy size={15} />, copy: o.key },
                      "divider",
                      { label: "삭제", icon: <IconTrash size={15} />, danger: true, onSelect: () => setModal({ kind: "delete", key: o.key }) },
                    ]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {nextHref && (
        <div className="between" style={{ padding: "12px 20px", borderTop: "1px solid var(--line)" }}>
          <span className="small muted">이 폴더에 파일이 더 있어요.</span>
          <div className="inline" style={{ gap: 6 }}>
            <Link href={href(prefix)} className="btn btn-sm">처음</Link>
            <Link href={nextHref} className="btn btn-sm">다음</Link>
          </div>
        </div>
      )}

      <Dialog open={modal?.kind === "preview"} onClose={() => setModal(null)} wide title={modal?.kind === "preview" ? base(modal.key) : ""}
        footer={modal?.kind === "preview" ? <>
          <button type="button" className="btn" onClick={() => open(modal.key, false)}>내려받기</button>
          <button type="button" className="btn btn-primary" onClick={() => setModal(null)}>닫기</button>
        </> : null}>
        {modal?.kind === "preview" && (
          // 서명 URL 이미지 미리보기. next/image 최적화는 외부 S3 주소라 쓰지 않는다
          // eslint-disable-next-line @next/next/no-img-element
          <img src={modal.url} alt={base(modal.key)} style={{ maxWidth: "100%", maxHeight: "60vh", objectFit: "contain", alignSelf: "center", borderRadius: 8, background: "var(--sunken)" }} />
        )}
      </Dialog>

      <Dialog open={modal?.kind === "delete"} onClose={() => !busy && setModal(null)} busy={busy} title="파일 삭제"
        description={modal?.kind === "delete" ? <span className="mono">{modal.key}</span> : null}
        footer={<>
          <button type="button" className="btn" onClick={() => setModal(null)} disabled={busy}>취소</button>
          <button type="button" className="btn btn-danger" disabled={busy} onClick={async () => {
            if (modal?.kind !== "delete") return;
            setBusy(true); setError(null);
            try { await api.deleteObject(app, bucket.name, modal.key); setModal(null); router.refresh(); }
            catch (e) { setError(errText(e)); setModal(null); }
            finally { setBusy(false); }
          }}>{busy ? "삭제 중…" : "삭제"}</button>
        </>}>
        <div className="notice">{bucket.versioning ? "버저닝이 켜진 버킷이라 이전 버전은 남아 있어요." : "지운 파일은 되살릴 수 없어요."}</div>
      </Dialog>

      <Dialog open={modal?.kind === "folder"} onClose={() => setModal(null)} title="새 폴더"
        description="S3에는 폴더가 따로 없어요. 폴더로 들어간 뒤 파일을 올리면 그 경로로 만들어져요."
        footer={<>
          <button type="button" className="btn" onClick={() => setModal(null)}>취소</button>
          <button type="button" className="btn btn-primary" disabled={!/^[^/\\]+$/.test(folder.trim())} onClick={() => { setModal(null); router.push(href(`${prefix}${folder.trim()}/`)); }}>들어가기</button>
        </>}>
        <label className="field">
          <span>폴더 이름</span>
          <div className="prefix-input"><span>/{prefix}</span><input type="text" value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="images" autoComplete="off" autoFocus /></div>
        </label>
      </Dialog>

      {modal?.kind === "presign" && <PresignDialog app={app} bucket={bucket.name} initialKey={modal.key} onClose={() => setModal(null)} />}
    </section>
  );
}

function FolderIcon() {
  return (
    <span style={{ color: "var(--c-db)", display: "inline-flex" }} aria-hidden="true">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" fillOpacity=".18" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" /></svg>
    </span>
  );
}

function FileIcon({ image }: { image: boolean }) {
  return (
    <span style={{ color: image ? "var(--c-bucket)" : "var(--muted)", display: "inline-flex" }} aria-hidden="true">
      {image ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-5-5L5 21" /></svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" /><path d="M14 3v6h6" /></svg>
      )}
    </span>
  );
}
