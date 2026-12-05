"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// 앱 등록은 개요 화면의 "새 앱" 버튼으로 들어간다
const items = [
  { href: "/", label: "개요" },
  { href: "/databases", label: "데이터베이스" },
  { href: "/buckets", label: "버킷" },
  { href: "/keys", label: "액세스 키" },
  { href: "/audit", label: "감사 로그" },
  { href: "/settings", label: "설정" },
];

export default function NavLinks() {
  const path = usePathname();
  return (
    <nav aria-label="주 메뉴" className="nav">
      {items.map((it) => {
        const active = it.href === "/" ? path === "/" || path.startsWith("/apps") : path.startsWith(it.href);
        return <Link key={it.href} href={it.href} aria-current={active ? "page" : undefined}>{it.label}</Link>;
      })}
    </nav>
  );
}
