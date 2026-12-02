import Link from "next/link";

export default function NotFound() {
  return (
    <main className="container" style={{ alignItems: "center", textAlign: "center", paddingTop: 120 }}>
      <div className="num muted" style={{ fontSize: 56, fontWeight: 800, letterSpacing: "-0.04em" }}>404</div>
      <h1 style={{ margin: 0, fontSize: 22 }}>페이지를 찾을 수 없어요</h1>
      <Link href="/" className="btn btn-primary" style={{ marginTop: 8 }}>개요로 돌아가기</Link>
    </main>
  );
}
