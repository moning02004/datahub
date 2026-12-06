import { bytes } from "@/lib/format";
import type { Overview } from "@/lib/types";
import DiskMeter from "./DiskMeter";

/** 데이터 디스크 사용량 (설정 > 시스템). 콘솔이 모르는 사용량은 "기타" */
export default function DiskCard({ o }: { o: Overview }) {
  const disk = o.disk;
  const usedPct = disk && disk.total_bytes ? Math.round((disk.used_bytes / disk.total_bytes) * 100) : 0;
  return (
    <section className="card card-pad stack" style={{ gap: 18 }} aria-label="데이터 디스크">
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <h2>데이터 디스크</h2>
          <div className="inline" style={{ alignItems: "baseline", gap: 10, marginTop: 6 }}>
            <span className="num" style={{ fontSize: 28, fontWeight: 750, letterSpacing: "-0.03em" }}>{bytes(disk?.used_bytes)}</span>
            <span className="muted">/ {bytes(disk?.total_bytes)}</span>
          </div>
        </div>
        <span className={`badge ${usedPct >= 80 ? "badge-danger" : "badge-ok"}`}>{usedPct}% 사용 · 여유 {bytes(disk?.free_bytes)}</span>
      </div>
      <DiskMeter o={o} />
    </section>
  );
}
