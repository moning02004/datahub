import Link from "next/link";
import { notFound } from "next/navigation";
import BucketsPanel from "@/components/BucketsPanel";
import DbUsersPanel from "@/components/DbUsersPanel";
import DeleteAppButton from "@/components/DeleteAppButton";
import RegenerateCredentialsButton from "@/components/RegenerateCredentialsButton";
import { IconChevron } from "@/components/Icons";
import KeysPanel from "@/components/KeysPanel";
import DatabasesPanel from "@/components/DatabasesPanel";
import { ApiError } from "@/lib/api";
import { api } from "@/lib/server-api";
import { engineLabel, measured, when } from "@/lib/format";
import type { AppDetail } from "@/lib/types";

export const dynamic = "force-dynamic";

const TABS = [
  { id: "overview", label: "개요" },
  { id: "database", label: "데이터베이스" },
  { id: "buckets", label: "버킷" },
  { id: "keys", label: "액세스 키" },
] as const;
type Tab = (typeof TABS)[number]["id"];

export default async function AppDetailPage({ params, searchParams }: {
  params: Promise<{ name: string }>; searchParams: Promise<{ tab?: string }>;
}) {
  const { name } = await params;
  const { tab: rawTab } = await searchParams;
  let app: AppDetail;
  let owner = false;
  try {
    const [a, me] = await Promise.all([api.app(name), api.me()]);
    app = a;
    owner = me.role === "owner";
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }
  const tabs = TABS.filter((t) => t.id !== "database" || app.db_engine);
  const tab: Tab = tabs.some((t) => t.id === rawTab) ? (rawTab as Tab) : "overview";
  const db = app.name.replaceAll("-", "_");
  const count: Partial<Record<Tab, number>> = { database: app.databases.length, buckets: app.buckets.length, keys: app.access_keys.length };

  return (
    <main className="container">
      <div>
        <div className="crumbs"><Link href="/">개요</Link><IconChevron size={12} /><span>앱</span></div>
        <div className="page-header">
          <div>
            <div className="inline" style={{ gap: 10 }}>
              <h1>{app.name}</h1>
              {app.db_engine && <span className="badge badge-tone" style={{ color: app.db_engine === "mysql" ? "var(--c-db)" : "var(--c-bucket)" }}>{engineLabel(app.db_engine)}</span>}
            </div>
            <p>{when(app.created_at)} 등록</p>
          </div>
          <div className="inline" style={{ gap: 8 }}>
            {owner && <RegenerateCredentialsButton app={app} />}
            <DeleteAppButton app={app} />
          </div>
        </div>
      </div>

      <nav className="tabs" aria-label="앱 메뉴">
        {tabs.map((t) => (
          <Link key={t.id} href={t.id === "overview" ? `/apps/${app.name}` : `/apps/${app.name}?tab=${t.id}`} className="tab" aria-current={tab === t.id ? "page" : undefined}>
            {t.label}{count[t.id] !== undefined && <span className="count">{count[t.id]}</span>}
          </Link>
        ))}
      </nav>

      {tab === "overview" && <OverviewTab app={app} db={db} />}
      {tab === "database" && app.db_engine && (
        <>
          <DatabasesPanel app={app.name} engine={app.db_engine} owner={db} databases={app.databases}
            publicHost={app.db_endpoint ?? { host: "", port: 0 }} />
          <DbUsersPanel app={app.name} engine={app.db_engine} db={db} databases={app.databases} users={app.db_users} />
        </>
      )}
      {tab === "buckets" && <BucketsPanel app={app.name} buckets={app.buckets} />}
      {tab === "keys" && <KeysPanel app={app.name} keys={app.access_keys} buckets={app.buckets} />}
    </main>
  );
}

function OverviewTab({ app, db }: { app: AppDetail; db: string }) {
  const href = (t: string) => `/apps/${app.name}?tab=${t}`;
  return (
    <>
      <div className="grid-4">
        <div className="stat">
          <div className="stat-label"><span className="dot" style={{ background: "var(--c-db)" }} />데이터베이스</div>
          <div className="stat-value">{app.db_engine ? measured(app.usage.db_bytes) : "—"}</div>
          <div className="stat-sub">{app.db_engine ? `${engineLabel(app.db_engine)} · ${app.databases.length}개` : "없음"}</div>
        </div>
        <div className="stat">
          <div className="stat-label"><span className="dot" style={{ background: "var(--c-bucket)" }} />버킷</div>
          <div className="stat-value">{app.buckets.length ? measured(app.usage.bucket_bytes) : "—"}</div>
          <div className="stat-sub">버킷 {app.buckets.length}개 · 파일 {app.usage.bucket_objects?.toLocaleString() ?? 0}개</div>
        </div>
        <div className="stat">
          <div className="stat-label"><span className="dot" style={{ background: "var(--accent)" }} />액세스 키</div>
          <div className="stat-value">{app.access_keys.length}</div>
          <div className="stat-sub">DB 계정 {app.db_users.length}개</div>
        </div>
      </div>

      <section className="card" style={{ overflow: "hidden" }} aria-label="리소스">
        <div className="card-header"><div><h2>리소스</h2></div></div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>종류</th><th>이름</th><th>설정</th><th className="t-right">크기</th><th /></tr></thead>
            <tbody>
              {app.db_engine && app.databases.map((x) => (
                <tr key={x.name}>
                  <td><span className="inline" style={{ gap: 8 }}><span className="dot" style={{ background: "var(--c-db)" }} />데이터베이스</span></td>
                  <td className="mono" style={{ fontWeight: 600 }}>{x.name}</td>
                  <td className="small muted">{engineLabel(app.db_engine)} · 계정 {app.db_users.filter((u) => u.role === "owner" || u.grants.some((g) => g.database === x.name)).length}개</td>
                  <td className="t-right num">{measured(x.bytes)}</td>
                  <td className="t-right"><Link href={href("database")} className="small">관리</Link></td>
                </tr>
              ))}
              {app.buckets.map((b) => (
                <tr key={b.name}>
                  <td><span className="inline" style={{ gap: 8 }}><span className="dot" style={{ background: "var(--c-bucket)" }} />버킷</span></td>
                  <td className="mono" style={{ fontWeight: 600 }}>{b.name}</td>
                  <td><span className={`badge ${b.access === "public" ? "badge-warn" : ""}`}>{b.access === "public" ? "공개 읽기" : "비공개"}</span></td>
                  <td className="t-right num">{measured(b.bytes)}</td>
                  <td className="t-right"><Link href={href("buckets")} className="small">관리</Link></td>
                </tr>
              ))}
              {!app.db_engine && app.buckets.length === 0 && <tr><td colSpan={5} className="empty">리소스가 없어요.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
