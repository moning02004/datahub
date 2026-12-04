import { redirect } from "next/navigation";
import LoginForm from "@/components/LoginForm";
import { IconBucket, IconDb, IconKey, Logo } from "@/components/Icons";
import { api } from "@/lib/server-api";

export const dynamic = "force-dynamic";
export const metadata = { title: "로그인 · Data Console" };

export default async function LoginPage() {
  // 이미 로그인했으면 개요로 (api 에 연결이 안 되면 그냥 로그인 화면을 보여준다)
  const me = await api.meOrNull().catch(() => null);
  if (me) redirect("/");

  return (
    <main className="login">
      <section className="login-hero" aria-label="소개">
        <div className="brand" style={{ color: "#fff" }}>
          <span className="brand-mark" style={{ background: "rgba(255,255,255,.16)" }}><Logo size={16} /></span>
          Data Console
        </div>
        <div className="login-copy">
          <h1>데이터베이스와 스토리지를<br />한 곳에서.</h1>
          <p>앱을 등록하면 DB, 계정, 버킷, 액세스 키가 한 번에 준비돼요. 사용량과 변경 기록도 바로 확인하세요.</p>
          <ul>
            <li><span><IconDb /></span>Postgres · MySQL 데이터베이스와 계정</li>
            <li><span><IconBucket /></span>비공개·공개 버킷과 임시 공개 링크</li>
            <li><span><IconKey /></span>버킷 범위로 제한된 액세스 키</li>
          </ul>
        </div>
        <div className="login-foot">홈랩 내부망 전용</div>
      </section>
      <section className="login-panel" aria-label="로그인">
        <div className="login-box">
          <h2 style={{ fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>로그인</h2>
          <p className="muted" style={{ margin: "6px 0 28px" }}>관리자 계정으로 로그인하세요.</p>
          <LoginForm />
        </div>
      </section>
    </main>
  );
}
