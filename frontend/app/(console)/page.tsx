import Link from "next/link";
import DiskMeter from "@/components/DiskMeter";
import { IconActivity, IconArrowRight, IconBucket, IconDb, IconKey, IconPlus } from "@/components/Icons";
import RowMenu from "@/components/RowMenu";
import { api } from "@/lib/server-api";
import { actionLabel, ago, bytes, engineLabel, measured, sumOrNull } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function OverviewPage() {
  const [o, apps, logs] = await Promise.all([
    api.overview().catch(() => null),
    api.apps().catch(() => []),
    api.audit({ limit: 6 }).catch(() => []),
  ]);
  const disk = o?.disk;
  const usedPct = disk && disk.total_bytes ? Math.round((disk.used_bytes / disk.total_bytes) * 100) : 0;

  return (
    <main className="container">
      <div className="page-header">
        <div>
          <h1>개요</h1>
          <p>데이터 디스크와 앱별 사용량을 한눈에 봐요.</p>
        </div>
        <Link href="/apps/new" className="btn btn-primary"><IconPlus /> 새 앱</Link>
      </div>

      {!o ? (
        <div className="notice notice-danger">API에 연결할 수 없어요. api 컨테이너와 API_INTERNAL_URL 을 확인하세요.</div>
      ) : (
        <>
          <section className="card card-pad stack" style={{ gap: 18 }} aria-label="데이터 디스크">
            <div className="between" style={{ alignItems: "flex-end" }}>
              <div>
                <div className="muted small" style={{ fontWeight: 500 }}>데이터 디스크</div>
                <div className="inline" style={{ alignItems: "baseline", gap: 10, marginTop: 4 }}>
                  <span className="num" style={{ fontSize: 32, fontWeight: 750, letterSpacing: "-0.03em" }}>{bytes(disk?.used_bytes)}</span>
                  <span className="muted">/ {bytes(disk?.total_bytes)}</span>
                </div>
              </div>
              <span className={`badge ${usedPct >= 80 ? "badge-danger" : "badge-ok"}`}>{usedPct}% 사용 · 여유 {bytes(disk?.free_bytes)}</span>
            </div>
            <DiskMeter o={o} />
          </section>

          <div className="grid-4">
            <Stat color="var(--c-db)" label="데이터베이스" value={measured(sumOrNull(o.db_postgres_bytes, o.db_mysql_bytes))} sub={`PostgreSQL ${measured(o.db_postgres_bytes)} · MySQL ${measured(o.db_mysql_bytes)}`} />
            <Stat color="var(--c-bucket)" label="버킷" value={measured(o.buckets_bytes)} sub={o.bucket_count == null ? "목록 측정 불가" : `${o.bucket_count}개`} />
            <Stat color="var(--c-backup)" label="백업" value={measured(o.backups_bytes)} sub="준비 중" />
            <Stat color="var(--c-vol)" label="볼륨" value={measured(o.volumes_bytes)} sub="준비 중" />
          </div>
        </>
      )}

      <div className="row">
        <section className="card" style={{ flex: "3 1 560px", minWidth: 0, overflow: "hidden" }} aria-label="앱">
          <div className="card-header">
            <div><h2>앱</h2><p>{apps.length}개 등록됨</p></div>
          </div>
          {apps.length === 0 ? (
            <div className="empty"><b>등록된 앱이 없어요</b>앱을 등록하면 DB와 버킷이 함께 만들어져요.<div style={{ marginTop: 14 }}><Link href="/apps/new" className="btn btn-primary btn-sm"><IconPlus size={14} /> 새 앱</Link></div></div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>이름</th><th>데이터베이스</th><th className="t-right">DB 용량</th><th className="t-right">버킷 용량</th><th>등록</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
                <tbody>
                  {apps.map((a) => (
                    <tr key={a.name}>
                      <td>
                        <Link href={`/apps/${a.name}`} style={{ fontWeight: 650, color: "var(--text)" }}>{a.name}</Link>
                        <div className="xs muted inline" style={{ gap: 10, marginTop: 2 }}>
                          {a.db_engine && <span className="inline" style={{ gap: 4 }}><IconDb size={12} />1</span>}
                          {a.buckets.length > 0 && <span className="inline" style={{ gap: 4 }}><IconBucket size={12} />{a.buckets.length}</span>}
                        </div>
                      </td>
                      <td>{a.db_engine ? <span className="badge badge-tone" style={{ color: a.db_engine === "mysql" ? "var(--c-db)" : "var(--c-bucket)" }}>{engineLabel(a.db_engine)}</span> : <span className="muted">—</span>}</td>
                      <td className="t-right num">{a.db_engine ? measured(a.usage.db_bytes) : "—"}</td>
                      <td className="t-right num">{a.buckets.length ? measured(a.usage.bucket_bytes) : "—"}</td>
                      <td className="muted small">{ago(a.created_at)}</td>
                      <td className="actions">
                        <RowMenu label={`${a.name} 작업`} items={[
                          { label: "앱 열기", icon: <IconArrowRight size={15} />, href: `/apps/${a.name}` },
                          !!a.db_engine && { label: "데이터베이스", icon: <IconDb size={15} />, href: `/apps/${a.name}?tab=database` },
                          { label: "버킷", icon: <IconBucket size={15} />, href: `/apps/${a.name}?tab=buckets` },
                          { label: "액세스 키", icon: <IconKey size={15} />, href: `/apps/${a.name}?tab=keys` },
                        ]} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <aside className="stack" style={{ flex: "1 1 280px", minWidth: 0, gap: 20 }}>
          <section className="card" aria-label="서비스 상태">
            <div className="card-header" style={{ paddingBottom: 8 }}><h2>서비스</h2></div>
            <div className="card-body stack" style={{ gap: 2 }}>
              {Object.entries(o?.services ?? {}).map(([name, up]) => (
                <div key={name} className="between" style={{ padding: "8px 0" }}>
                  <span style={{ fontWeight: 600 }}>{{ postgres: "PostgreSQL", mysql: "MySQL", rustfs: "RustFS (S3)" }[name] ?? name}</span>
                  <span className={`badge ${up ? "badge-ok" : "badge-danger"}`}><span className="dot" style={{ background: "currentColor", width: 6, height: 6 }} />{up ? "정상" : "중단"}</span>
                </div>
              ))}
            </div>
          </section>
          <section className="card" aria-label="최근 활동">
            <div className="card-header" style={{ paddingBottom: 8 }}>
              <h2>최근 활동</h2>
              <Link href="/audit" className="small">전체 보기</Link>
            </div>
            <div className="card-body stack" style={{ gap: 0 }}>
              {logs.length === 0 && <div className="muted small" style={{ padding: "8px 0" }}>기록 없음</div>}
              {logs.map((l, i) => (
                <div key={i} className="inline" style={{ gap: 12, padding: "9px 0", alignItems: "flex-start", flexWrap: "nowrap" }}>
                  <span style={{ marginTop: 2, color: l.ok ? "var(--muted)" : "var(--danger)" }}><IconActivity size={14} /></span>
                  <div style={{ minWidth: 0 }}>
                    <div className="small" style={{ fontWeight: 600, color: l.ok ? undefined : "var(--danger)" }}>{actionLabel(l.action)}{l.ok ? "" : " 실패"}</div>
                    <div className="xs muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{l.target} · {ago(l.at)}</div>
                  </div>
                </div>
              ))}
            </div>
          </section>
        </aside>
      </div>
    </main>
  );
}

function Stat({ color, label, value, sub }: { color: string; label: string; value: string; sub: string }) {
  return (
    <div className="stat">
      <div className="stat-label"><span className="dot" style={{ background: color }} />{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-sub">{sub}</div>
    </div>
  );
}
