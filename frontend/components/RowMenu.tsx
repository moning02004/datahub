"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

// href·copy 항목은 서버 컴포넌트에서도 넘길 수 있다 (함수가 없어서)
export type MenuItem =
  | { label: string; icon?: React.ReactNode; onSelect: () => void; danger?: boolean; href?: never; copy?: never }
  | { label: string; icon?: React.ReactNode; href: string; danger?: never; onSelect?: never; copy?: never }
  | { label: string; icon?: React.ReactNode; copy: string; danger?: never; onSelect?: never; href?: never }
  | "divider";

/**
 * 표의 행 작업용 ⋮ 메뉴. 표가 overflow 영역 안에 있어도 잘리지 않도록 body 에 띄운다(position: fixed).
 * 키보드: Enter/Space/↓ 로 열기, ↑↓ 이동, Esc 닫기.
 */
export default function RowMenu({ items, label = "작업" }: { items: (MenuItem | false | null | undefined | "")[]; label?: string }) {
  const list = items.filter(Boolean) as MenuItem[];
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  const close = (focus = true) => { setOpen(false); if (focus) btn.current?.focus(); };

  useLayoutEffect(() => {
    if (!open || !btn.current || !menu.current) return;
    const r = btn.current.getBoundingClientRect();
    const m = menu.current.getBoundingClientRect();
    const below = r.bottom + 4 + m.height <= window.innerHeight - 8;
    setPos({ top: below ? r.bottom + 4 : Math.max(8, r.top - 4 - m.height), left: Math.max(8, Math.min(r.right - m.width, window.innerWidth - m.width - 8)) });
    menu.current.querySelector<HTMLElement>("[role=menuitem]")?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!menu.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) close(false);
    };
    const onScroll = () => close(false);
    document.addEventListener("mousedown", onDown);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
    };
  }, [open]);

  function onKey(e: React.KeyboardEvent) {
    const els = Array.from(menu.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []);
    const i = els.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); els[(i + 1) % els.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); els[(i - 1 + els.length) % els.length]?.focus(); }
    else if (e.key === "Tab") close(false);
  }

  if (list.length === 0) return null;
  return (
    <>
      <button ref={btn} type="button" className="btn btn-ghost btn-icon btn-sm row-menu-btn" aria-label={label} title={label}
        aria-haspopup="menu" aria-expanded={open}
        onClick={() => { setPos(null); setOpen((v) => !v); }}
        onKeyDown={(e) => { if (e.key === "ArrowDown" && !open) { e.preventDefault(); setPos(null); setOpen(true); } }}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="12" cy="5" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="12" cy="19" r="1.8" /></svg>
      </button>
      {open && createPortal(
        <div ref={menu} role="menu" aria-label={label} className="menu" onKeyDown={onKey}
          style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999 }}>
          {list.map((it, i) =>
            it === "divider" ? <div key={`d${i}`} className="menu-divider" role="separator" /> :
            it.href ? (
              <Link key={it.label} href={it.href} role="menuitem" className="menu-item" onClick={() => close(false)}>{it.icon}<span>{it.label}</span></Link>
            ) : (
              <button key={it.label} type="button" role="menuitem" className={`menu-item${it.danger ? " danger" : ""}`}
                onClick={() => { close(false); if (it.copy !== undefined) copy(it.copy); else it.onSelect?.(); }}>{it.icon}<span>{it.label}</span></button>
            ),
          )}
        </div>,
        document.body,
      )}
    </>
  );
}

/** 클립보드 복사 + 짧은 알림 */
export function copy(text: string, what = "복사했어요") {
  navigator.clipboard.writeText(text);
  toast(what);
}

export function toast(msg: string) {
  const el = document.createElement("div");
  el.className = "toast";
  el.setAttribute("role", "status");
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.classList.add("out"), 1400);
  setTimeout(() => el.remove(), 1800);
}
