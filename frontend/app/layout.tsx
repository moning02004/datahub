import type { Metadata } from "next";
import { cookies } from "next/headers";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./globals.css";

export const metadata: Metadata = { title: "Data Console" };

// 테마: 사용자가 고른 값은 쿠키(theme)로 서버가 바로 넣는다 → 깜빡임 없음, 스크립트 불필요.
// 고르기 전에는 data-theme 이 없고 CSS 가 OS 설정(prefers-color-scheme)을 따른다.
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const t = (await cookies()).get("theme")?.value;
  const theme = t === "dark" || t === "light" ? t : undefined;
  return (
    <html lang="ko" data-theme={theme}>
      <body>{children}</body>
    </html>
  );
}
