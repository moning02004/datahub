import TopBar from "@/components/TopBar";
import { api } from "@/lib/server-api";

export const dynamic = "force-dynamic";

// 로그인하지 않았으면 api 가 401 → lib/api 가 /login 으로 보낸다
export default async function ConsoleLayout({ children }: { children: React.ReactNode }) {
  const me = await api.me();
  return (
    <>
      <TopBar user={me.name || me.username} />
      {children}
    </>
  );
}
