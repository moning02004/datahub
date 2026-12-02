import Link from "next/link";
import { IconArrowRight, IconCopy } from "@/components/Icons";
import RowMenu from "@/components/RowMenu";
import { api } from "@/lib/server-api";
import { ago } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata = { title: "액세스 키 · Data Console" };

const PERM: Record<string, string> = { rw: "읽기·쓰기", ro: "읽기 전용", wo: "쓰기 전용" };

export default async function KeysPage() {
  const keys = await api.keys();
  return (
    <main className="container">
      <div className="page-header">
        <div><h1>액세스 키</h1><p>콘솔이 발급한 모든 S3 키예요. 발급과 회수는 각 앱 화면에서 해요.</p></div>
      </div>
      <section className="card" style={{ overflow: "hidden" }}>
        <div className="card-header"><div><h2>{keys.length}개</h2></div></div>
        {keys.length === 0 ? <div className="empty"><b>발급된 키가 없어요</b>앱 화면의 액세스 키 탭에서 발급하세요.</div> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>앱</th><th>이름</th><th>액세스 키 ID</th><th>권한</th><th>발급</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
              <tbody>
                {keys.map((k) => (
                  <tr key={k.access_key_id}>
                    <td><Link href={`/apps/${k.app}?tab=keys`} style={{ fontWeight: 600 }}>{k.app}</Link></td>
                    <td style={{ fontWeight: 600 }}>{k.name}</td>
                    <td className="mono small">{k.access_key_id}</td>
                    <td><span className="badge">{PERM[k.permission] ?? k.permission}</span></td>
                    <td className="small muted">{ago(k.created_at)}</td>
                    <td className="actions">
                      <RowMenu label={`${k.name} 작업`} items={[
                        { label: "회수·발급 (앱 화면)", icon: <IconArrowRight size={15} />, href: `/apps/${k.app}?tab=keys` },
                        { label: "액세스 키 ID 복사", icon: <IconCopy size={15} />, copy: k.access_key_id },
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
