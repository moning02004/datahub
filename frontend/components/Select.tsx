"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { IconCheck } from "./Icons";

export type SelectOption<T extends string | number> = { value: T; label: string };

/**
 * 네이티브 <select> 대신 쓰는 드롭다운 (모양을 콘솔 디자인에 맞추려고).
 * - 목록은 body(또는 열린 <dialog> 안 — 모달은 top layer 라 body 에 띄우면 가려진다)에 position: fixed 로 띄운다 → 표·카드의 overflow 에 안 잘린다
 * - 키보드: Enter/Space/↓↑ 로 열기, ↑↓·Home/End 이동, Enter/Space 선택, Esc 닫기, 글자를 치면 그 글자로 시작하는 항목으로
 * - 접근성: button[aria-haspopup=listbox] + ul[role=listbox] > li[role=option][aria-selected]
 */
export default function Select<T extends string | number>({
  value, options, onChange, disabled, size, label, title, id, width,
}: {
  value: T;
  options: SelectOption<T>[];
  onChange: (v: T) => void;
  disabled?: boolean;
  size?: "sm";
  label?: string; // aria-label (보이는 <label> 이 없을 때)
  title?: string;
  id?: string;
  width?: number | string;
}) {
  const btn = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [pos, setPos] = useState<{ top: number; left: number; width: number } | null>(null);
  const [host, setHost] = useState<Element | null>(null);
  const current = options.find((o) => o.value === value);

  function openList() {
    if (disabled) return;
    setActive(Math.max(0, options.findIndex((o) => o.value === value)));
    setHost(btn.current?.closest("dialog[open]") ?? document.body);
    setPos(null);
    setOpen(true);
  }
  function close(focus = true) { setOpen(false); if (focus) btn.current?.focus(); }
  function pick(i: number) { const o = options[i]; if (o && o.value !== value) onChange(o.value); close(); }

  useLayoutEffect(() => {
    if (!open || !btn.current || !list.current) return;
    const r = btn.current.getBoundingClientRect();
    const m = list.current.getBoundingClientRect();
    const below = r.bottom + 4 + m.height <= window.innerHeight - 8;
    setPos({
      top: below ? r.bottom + 4 : Math.max(8, r.top - 4 - m.height),
      left: Math.max(8, Math.min(r.left, window.innerWidth - Math.max(m.width, r.width) - 8)),
      width: r.width,
    });
    list.current.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!list.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) close(false);
    };
    const onScroll = (e: Event) => { if (!list.current?.contains(e.target as Node)) close(false); };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
    };
  }, [open]);

  useEffect(() => {
    if (open) list.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  function onListKey(e: React.KeyboardEvent) {
    const n = options.length;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } // dialog 까지 닫히지 않게
    else if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => (i + 1) % n); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => (i - 1 + n) % n); }
    else if (e.key === "Home") { e.preventDefault(); setActive(0); }
    else if (e.key === "End") { e.preventDefault(); setActive(n - 1); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(active); }
    else if (e.key === "Tab") close(false);
    else if (e.key.length === 1) {
      const k = e.key.toLowerCase();
      const j = options.findIndex((o, idx) => idx > active && o.label.toLowerCase().startsWith(k));
      const f = j >= 0 ? j : options.findIndex((o) => o.label.toLowerCase().startsWith(k));
      if (f >= 0) setActive(f);
    }
  }

  return (
    <>
      <button ref={btn} id={id} type="button" className={`select-btn${size === "sm" ? " select-sm" : ""}`} disabled={disabled}
        aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? listId : undefined} aria-label={label} title={title}
        style={width !== undefined ? { width } : undefined}
        onClick={() => (open ? close(false) : openList())}
        onKeyDown={(e) => {
          if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); openList(); }
        }}>
        <span className="select-value">{current?.label ?? "선택"}</span>
        <svg className="select-caret" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && host && createPortal(
        <ul ref={list} id={listId} role="listbox" tabIndex={-1} className="menu select-list" aria-label={label}
          aria-activedescendant={`${listId}-${active}`} onKeyDown={onListKey}
          style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999, minWidth: pos?.width }}>
          {options.map((o, i) => (
            <li key={String(o.value)} id={`${listId}-${i}`} data-i={i} role="option" aria-selected={o.value === value}
              className={`menu-item select-option${i === active ? " active" : ""}`}
              onMouseEnter={() => setActive(i)} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(i)}>
              <span>{o.label}</span>
              {o.value === value && <IconCheck size={14} />}
            </li>
          ))}
        </ul>,
        host,
      )}
    </>
  );
}
