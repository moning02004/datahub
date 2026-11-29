import Link from "next/link";
import DiskMeter from "@/components/DiskMeter";
import { api } from "@/lib/api";
import { bytes, engineColor, engineLabel, when } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function OverviewPage() {
  const [o, apps, logs] = await Promise.all([
    api.overview().catch(() => null),
    api.apps().catch(() => []),
    api.audit(6).catch(() => []),
  ]);

  return (
    <main className="container">
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="eyebrow">Overview</div>
          <h1>스토리지 개요</h1>
        </div>
        <Link href="/apps/new" className="btn btn-primary" style={{ height: 44 }}>+ 새 앱 등록</Link>
      </div>

      {!o ? (
        <div className="notice notice-danger">API에 연결할 수 없어요. backend 컨테이너와 API_INTERNAL_URL 을 확인하세요.</div>
      ) : (
        <section className="panel" style={{ padding: 24, display: "flex", flexDirection: "column", gap: 18 }} aria-label="데이터 디스크">
          <div className="between" style={{ alignItems: "baseline" }}>
            <div style={{ display: "flex", alignItems: "baseline", gap: 14, flexWrap: "wrap" }}>
              <span className="mono" style={{ fontSize: 44, fontWeight: 600, letterSpacing: "-0.03em" }}>{bytes(o.disk?.used_bytes)}</span>
              <span className="muted">/ {bytes(o.disk?.total_bytes)} 사용 · /srv</span>
            </div>
            <span className="mono" style={{ fontSize: 13, color: "var(--accent-ink)" }}>여유 {bytes(o.disk?.free_bytes)}</span>
          </div>
          <DiskMeter o={o} />
          <div className="kpis">
            <Kpi color="var(--c-bucket)" label="버킷" value={bytes(o.buckets_bytes)} sub={`${o.bucket_count}개`} />
            <Kpi color="var(--c-backup)" label="백업" value={bytes(o.backups_bytes)} sub="/srv/backups" />
            <Kpi color="var(--c-db)" label="DB" value={bytes(o.db_postgres_bytes + o.db_mysql_bytes)} sub={`Postgres ${bytes(o.db_postgres_bytes)} · MySQL ${bytes(o.db_mysql_bytes)}`} />
            <Kpi color="var(--c-vol)" label="볼륨" value={bytes(o.volumes_bytes)} sub="/srv/volumes" />
          </div>
        </section>
      )}

      <div className="row">
        <section className="panel" style={{ flex: "3 1 640px", minWidth: 0, overflow: "hidden" }} aria-label="앱별 사용량">
          <div className="panel-pad"><h2>앱별 사용량</h2></div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>앱</th><th>DB</th><th>DB 용량</th><th>버킷</th><th>볼륨</th><th>등록</th></tr></thead>
              <tbody>
                {apps.length === 0 && <tr><td colSpan={6} className="muted">등록된 앱이 없어요.</td></tr>}
                {apps.map((a) => (
                  <tr key={a.name}>
                    <td><Link href={`/apps/${a.name}`} className="mono" style={{ fontWeight: 600 }}>{a.name}</Link></td>
                    <td style={{ color: engineColor(a.db_engine), fontSize: 12 }}>{engineLabel(a.db_engine)}</td>
                    <td className="mono">{bytes(a.usage.db_bytes)}</td>
                    <td className="mono">{bytes(a.usage.bucket_bytes)}</td>
                    <td className="mono">{bytes(a.usage.volume_bytes)}</td>
                    <td className="muted">{when(a.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <aside style={{ flex: "1 1 300px", minWidth: 0, display: "flex", flexDirection: "column", gap: 24 }}>
          <section className="panel panel-pad" aria-label="서비스">
            <h2 style={{ marginBottom: 6 }}>서비스</h2>
            {Object.entries(o?.services ?? {}).map(([name, up]) => (
              <div key={name} className="between" style={{ padding: "11px 0", borderTop: "1px solid var(--line)" }}>
                <span style={{ fontWeight: 600 }}>{name}</span>
                <span className="badge" style={{ color: up ? "var(--ok)" : "var(--danger)" }}>{up ? "UP" : "DOWN"}</span>
              </div>
            ))}
          </section>
          <section className="panel panel-pad" aria-label="최근 활동">
            <h2 style={{ marginBottom: 6 }}>최근 활동</h2>
            {logs.length === 0 && <div className="muted" style={{ padding: "10px 0" }}>기록 없음</div>}
            {logs.map((l, i) => (
              <div key={i} style={{ display: "flex", gap: 12, padding: "10px 0", borderTop: "1px solid var(--line)", fontSize: 13 }}>
                <span style={{ width: 3, borderRadius: 2, background: l.ok ? "var(--accent-ink)" : "var(--danger)", flexShrink: 0 }} />
                <div>
                  <div>{l.action} · <span className="mono">{l.target}</span></div>
                  <div className="mono muted" style={{ fontSize: 11, marginTop: 2 }}>{when(l.at)} · {l.actor}</div>
                </div>
              </div>
            ))}
          </section>
        </aside>
      </div>
    </main>
  );
}

function Kpi({ color, label, value, sub }: { color: string; label: string; value: string; sub: string }) {
  return (
    <div className="kpi">
      <div className="muted" style={{ fontSize: 13 }}><span className="swatch" style={{ background: color }} />{label}</div>
      <div className="kpi-value">{value}</div>
      <div className="muted" style={{ fontSize: 12 }}>{sub}</div>
    </div>
  );
}
