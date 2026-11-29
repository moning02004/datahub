import type { Overview } from "@/lib/types";

const CELLS = 50;

// 랙 유닛 스타일 디스크 미터. 사용 중인 카테고리는 최소 1칸으로 보이게 한다.
export default function DiskMeter({ o }: { o: Overview }) {
  const total = o.disk?.total_bytes ?? 0;
  const parts = [
    { v: o.buckets_bytes, c: "var(--c-bucket)" },
    { v: o.backups_bytes, c: "var(--c-backup)" },
    { v: o.db_postgres_bytes + o.db_mysql_bytes, c: "var(--c-db)" },
    { v: o.volumes_bytes, c: "var(--c-vol)" },
  ];
  const cells: string[] = [];
  for (const p of parts) {
    const n = total ? Math.max(p.v > 0 ? 1 : 0, Math.round((p.v / total) * CELLS)) : 0;
    for (let i = 0; i < n && cells.length < CELLS; i++) cells.push(p.c);
  }
  while (cells.length < CELLS) cells.push("var(--line)");
  return (
    <div role="img" aria-label="데이터 디스크 사용 비율" style={{ display: "grid", gridTemplateColumns: `repeat(${CELLS}, minmax(0, 1fr))`, gap: 3 }}>
      {cells.map((c, i) => <div key={i} style={{ height: 28, borderRadius: 2, background: c }} />)}
    </div>
  );
}
