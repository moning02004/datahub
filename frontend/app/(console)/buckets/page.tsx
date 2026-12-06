import Link from "next/link";
import { IconArrowRight, IconCopy, IconFolder } from "@/components/Icons";
import RowMenu from "@/components/RowMenu";
import { api } from "@/lib/server-api";
import { measured, sumOrNull } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata = { title: "버킷 · Data Console" };

export default async function BucketsPage() {
  const [all, addr] = await Promise.all([api.buckets(), api.addresses().catch(() => null)]);
  const buckets = all.filter((b) => b.app);  // 콘솔 밖 버킷은 설정 > 시스템 정보에 합계만
  const rustfsConsole = addr ? addr.rustfs_console_url || addr.default_rustfs_console_url : "";
  const total = sumOrNull(...buckets.map((b) => b.bytes));
  return (
    <main className="container">
      <div className="page-header">
        <div><h1>버킷</h1></div>
        {rustfsConsole && (
          <a href={rustfsConsole} target="_blank" rel="noreferrer" className="btn">RustFS 콘솔 <IconArrowRight size={14} /></a>
        )}
      </div>
      <section className="card" style={{ overflow: "hidden" }}>
        <div className="card-header"><div><h2>{buckets.length}개</h2><p>합계 {measured(total)}</p></div></div>
        {buckets.length === 0 ? <div className="empty"><b>버킷이 없어요</b></div> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>앱</th><th>이름</th><th>공개 범위</th><th className="t-right">크기</th><th className="t-right">파일</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
              <tbody>
                {buckets.map((b) => (
                  <tr key={b.name}>
                    <td><Link href={`/apps/${b.app}?tab=buckets`} style={{ fontWeight: 600 }}>{b.app}</Link></td>
                    <td>{b.app ? <Link href={`/apps/${b.app}/buckets/${b.name}`} className="mono" style={{ fontWeight: 600 }}>{b.name}</Link> : <span className="mono" style={{ fontWeight: 600 }}>{b.name}</span>}</td>
                    <td>{b.access ? <span className={`badge ${b.access === "public" ? "badge-warn" : ""}`}>{b.access === "public" ? "공개 읽기" : "비공개"}</span> : <span className="muted small">알 수 없음</span>}</td>
                    <td className="t-right num">{measured(b.bytes)}</td>
                    <td className="t-right num">{b.objects?.toLocaleString() ?? "—"}</td>
                    <td className="actions">
                      <RowMenu label={`${b.name} 작업`} items={[
                        b.app && { label: "파일 보기", icon: <IconFolder size={15} />, href: `/apps/${b.app}/buckets/${b.name}` },
                        b.app && { label: "앱의 버킷 관리", icon: <IconArrowRight size={15} />, href: `/apps/${b.app}?tab=buckets` },
                        { label: "버킷 이름 복사", icon: <IconCopy size={15} />, copy: b.name },
                      ]} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}
