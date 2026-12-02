import Link from "next/link";
import { IconCopy } from "@/components/Icons";
import RowMenu from "@/components/RowMenu";
import { api } from "@/lib/server-api";
import { actionLabel, when } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata = { title: "감사 로그 · Data Console" };

const PAGE = 50;
const FILTERS = [
  { v: "", label: "전체" }, { v: "app", label: "앱" }, { v: "dbuser", label: "DB 계정" }, { v: "db.restore", label: "덤프 복원" },
  { v: "bucket", label: "버킷" }, { v: "key", label: "액세스 키" }, { v: "auth", label: "로그인" },
];

export default async function AuditPage({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const sp = await searchParams;
  const page = Math.max(1, Number(sp.page) || 1);
  const action = sp.action ?? "";
  const q = sp.q ?? "";
  const failed = sp.failed === "1";
  const rows = await api.audit({ limit: PAGE + 1, offset: (page - 1) * PAGE, action, q, failed });
  const hasNext = rows.length > PAGE;
  const link = (over: Record<string, string | number | undefined>) => {
    const p = new URLSearchParams();
    const merged = { action, q, failed: failed ? "1" : "", page: String(page), ...over };
    for (const [k, v] of Object.entries(merged)) if (v && !(k === "page" && v === "1")) p.set(k, String(v));
    const s = p.toString();
    return s ? `/audit?${s}` : "/audit";
  };

  return (
    <main className="container">
      <div className="page-header">
        <div><h1>감사 로그</h1><p>콘솔에서 일어난 모든 변경과 로그인 기록이에요.</p></div>
      </div>
      <section className="card" style={{ overflow: "hidden" }}>
        <div className="card-header" style={{ alignItems: "flex-end" }}>
          <div className="inline" style={{ gap: 6 }}>
            {FILTERS.map((f) => (
              <Link key={f.v} href={link({ action: f.v, page: 1 })} className={`btn btn-sm ${action === f.v ? "btn-primary" : "btn-ghost"}`}>{f.label}</Link>
            ))}
            <Link href={link({ failed: failed ? "" : "1", page: 1 })} className={`btn btn-sm ${failed ? "btn-danger" : "btn-ghost"}`}>실패만</Link>
          </div>
          <form action="/audit" className="inline" style={{ gap: 6 }}>
            {action && <input type="hidden" name="action" value={action} />}
            {failed && <input type="hidden" name="failed" value="1" />}
            <input type="search" name="q" defaultValue={q} placeholder="대상·사용자 검색" style={{ width: 220, height: 32 }} />
            <button type="submit" className="btn btn-sm">검색</button>
          </form>
        </div>
        {rows.length === 0 ? <div className="empty"><b>기록이 없어요</b>조건을 바꿔 보세요.</div> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>시각</th><th>작업</th><th>대상</th><th>사용자</th><th>결과</th><th>내용</th><th className="actions"><span className="sr-only">작업</span></th></tr></thead>
              <tbody>
                {rows.slice(0, PAGE).map((r, i) => (
                  <tr key={i}>
                    <td className="small muted num">{when(r.at)}</td>
                    <td style={{ fontWeight: 600 }}>{actionLabel(r.action)}</td>
                    <td className="mono small">{r.target}</td>
                    <td className="small">{r.actor}</td>
                    <td><span className={`badge ${r.ok ? "badge-ok" : "badge-danger"}`}>{r.ok ? "성공" : "실패"}</span></td>
                    <td className="xs muted" style={{ maxWidth: 360, overflow: "hidden", textOverflow: "ellipsis" }} title={JSON.stringify(r.detail)}>{summary(r.detail)}</td>
                    <td className="actions">
                      <RowMenu label="기록 작업" items={[
                        { label: "대상 복사", icon: <IconCopy size={15} />, copy: r.target },
                        { label: "내용 복사 (JSON)", icon: <IconCopy size={15} />, copy: JSON.stringify({ at: r.at, actor: r.actor, action: r.action, target: r.target, ok: r.ok, detail: r.detail }, null, 2) },
                      ]} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="between" style={{ padding: "12px 20px", borderTop: "1px solid var(--line)" }}>
          <span className="small muted">{page}페이지</span>
          <div className="inline" style={{ gap: 6 }}>
            {page > 1 ? <Link href={link({ page: page - 1 })} className="btn btn-sm">이전</Link> : <span />}
            {hasNext && <Link href={link({ page: page + 1 })} className="btn btn-sm">다음</Link>}
          </div>
        </div>
      </section>
    </main>
  );
}

function summary(d: Record<string, unknown>): string {
  if (typeof d.error === "string" && d.error) return d.error;
  return Object.entries(d).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && v.length === 0))
    .slice(0, 4).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ");
}
