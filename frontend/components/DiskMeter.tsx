import { bytes, measured, sumOrNull } from "@/lib/format";
import type { Overview } from "@/lib/types";

// 디스크 사용 막대: 종류별 구간 + 기타(사용 중이지만 콘솔이 모르는 것) + 여유
// 측정 불가(null) 구간은 막대에서 빼고 범례에 "측정 불가"로 표시. 그때 "기타"도 정확하지 않으므로 숨긴다.
export default function DiskMeter({ o }: { o: Overview }) {
  const total = o.disk?.total_bytes ?? 0;
  const used = o.disk?.used_bytes ?? 0;
  const parts = [
    { label: "버킷", v: o.buckets_bytes, c: "var(--c-bucket)" },
    { label: "DB", v: sumOrNull(o.db_postgres_bytes, o.db_mysql_bytes), c: "var(--c-db)" },
    { label: "백업", v: o.backups_bytes, c: "var(--c-backup)" },
    { label: "볼륨", v: o.volumes_bytes, c: "var(--c-vol)" },
  ];
  const unknown = parts.some((p) => p.v == null);
  const known = parts.reduce((a, p) => a + (p.v ?? 0), 0);
  const other = unknown ? 0 : Math.max(0, used - known);
  const pct = (v: number) => (total ? Math.max(v > 0 ? 0.6 : 0, (v / total) * 100) : 0);
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div role="img" aria-label={`디스크 ${total ? Math.round((used / total) * 100) : 0}% 사용`}
        style={{ display: "flex", height: 12, borderRadius: 999, overflow: "hidden", background: "var(--line)", gap: 2 }}>
        {parts.map((p) => (p.v ?? 0) > 0 && <div key={p.label} style={{ width: `${pct(p.v ?? 0)}%`, background: p.c }} />)}
        {other > 0 && <div style={{ width: `${pct(other)}%`, background: "var(--dim)" }} />}
      </div>
      <div className="inline xs muted" style={{ gap: 16 }}>
        {parts.map((p) => (
          <span key={p.label} className="inline" style={{ gap: 6 }}><span className="dot" style={{ background: p.c }} />{p.label} <b className="num" style={{ color: "var(--text2)", fontWeight: 600 }}>{measured(p.v)}</b></span>
        ))}
        {!unknown && <span className="inline" style={{ gap: 6 }}><span className="dot" style={{ background: "var(--dim)" }} />기타 <b className="num" style={{ color: "var(--text2)", fontWeight: 600 }}>{bytes(other)}</b></span>}
      </div>
    </div>
  );
}
