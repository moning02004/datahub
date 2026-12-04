"use client";

import { useEffect, useRef } from "react";
import { IconX } from "./Icons";

/** 네이티브 <dialog> 모달. Esc·바깥 클릭으로 닫힌다 (busy 일 땐 막음). */
export default function Dialog({
  open, onClose, title, description, children, footer, wide, busy,
}: {
  open: boolean; onClose: () => void; title: string; description?: React.ReactNode;
  children: React.ReactNode; footer?: React.ReactNode; wide?: boolean; busy?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      className={`dialog${wide ? " wide" : ""}`}
      onCancel={(e) => { e.preventDefault(); if (!busy) onClose(); }}
      onClick={(e) => { if (e.target === ref.current && !busy) onClose(); }}
      aria-label={title}
    >
      {open && (
        <>
          <div className="dialog-head">
            <div>
              <h2>{title}</h2>
              {description && <p>{description}</p>}
            </div>
            <button type="button" className="btn btn-ghost btn-icon btn-sm" onClick={onClose} disabled={busy} aria-label="닫기"><IconX /></button>
          </div>
          <div className="dialog-body">{children}</div>
          {footer && <div className="dialog-foot">{footer}</div>}
        </>
      )}
    </dialog>
  );
}
