"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// TODO(next): 데이터베이스/버킷/볼륨/액세스 키/백업/감사 로그 페이지 추가 후 disabled 해제
const items = [
  { href: "/", label: "개요" },
  { href: "/apps/new", label: "앱 등록" },
  { href: "/databases", label: "데이터베이스", disabled: true },
  { href: "/buckets", label: "버킷", disabled: true },
  { href: "/keys", label: "액세스 키", disabled: true },
  { href: "/audit", label: "감사 로그", disabled: true },
];

export default function NavLinks() {
  const path = usePathname();
  return (
    <nav aria-label="주 메뉴" style={{ display: "flex", flexWrap: "wrap", gap: 2, flexGrow: 1 }}>
      {items.map((it) => {
        const active = it.href === "/" ? path === "/" : path.startsWith(it.href);
        const style = {
          padding: "19px 12px 17px",
          color: active ? "var(--text)" : "var(--muted)",
          fontWeight: active ? 600 : 400,
          borderBottom: `2px solid ${active ? "var(--accent-ink)" : "transparent"}`,
          opacity: it.disabled ? 0.45 : 1,
        };
        return it.disabled ? (
          <span key={it.href} style={style} title="준비 중">{it.label}</span>
        ) : (
          <Link key={it.href} href={it.href} style={style} aria-current={active ? "page" : undefined}>{it.label}</Link>
        );
      })}
    </nav>
  );
}
