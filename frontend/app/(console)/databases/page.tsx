import Link from "next/link";
import { IconArrowRight, IconCopy } from "@/components/Icons";
import RowMenu from "@/components/RowMenu";
import { api } from "@/lib/server-api";
import { bytes, engineLabel } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata = { title: "데이터베이스 · Data Console" };

export default async function DatabasesPage() {
  const dbs = await api.databases();
  const total = dbs.reduce((a, d) => a + d.bytes, 0);
  return (
    <main className="container">
      <div className="page-header">
        <div><h1>데이터베이스</h1><p>PostgreSQL·MySQL 의 모든 데이터베이스예요. 콘솔 밖에서 만든 것도 보여요.</p></div>
      </div>
      <section className="card" style={{ overflow: "hidden" }}>
        <div className="card-header"><div><h2>{dbs.length}개</h2><p>합계 {bytes(total)}</p></div></div>
        {dbs.length === 0 ? <div className="empty"><b>데이터베이스가 없어요</b>DB 서버에 연결할 수 없거나 아직 만든 DB가 없어요.</div> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>앱</th><th>이름</th><th>엔진</th><th className="t-right">크기</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
              <tbody>
                {dbs.map((d) => (
                  <tr key={`${d.engine}/${d.name}`}>
                    <td>{d.app ? <Link href={`/apps/${d.app}?tab=database`} style={{ fontWeight: 600 }}>{d.app}</Link> : <span className="muted small">콘솔 밖</span>}</td>
                    <td className="mono" style={{ fontWeight: 600 }}>{d.name}</td>
                    <td><span className="badge badge-tone" style={{ color: d.engine === "mysql" ? "var(--c-db)" : "var(--c-bucket)" }}>{engineLabel(d.engine)}</span></td>
                    <td className="t-right num">{bytes(d.bytes)}</td>
                    <td className="actions">
                      <RowMenu label={`${d.name} 작업`} items={[
                        d.app && { label: "계정·덤프 관리", icon: <IconArrowRight size={15} />, href: `/apps/${d.app}?tab=database` },
                        { label: "DB 이름 복사", icon: <IconCopy size={15} />, copy: d.name },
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
