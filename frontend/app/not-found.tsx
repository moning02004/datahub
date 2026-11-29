import Link from "next/link";

export default function NotFound() {
  return (
    <main className="container">
      <h1>찾을 수 없어요</h1>
      <Link href="/">개요로 돌아가기</Link>
    </main>
  );
}
