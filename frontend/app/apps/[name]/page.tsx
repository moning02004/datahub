import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { bytes, engineColor, engineLabel, when } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function AppDetailPage({ params }: { params: Promise<{ name: string }> }) {
  const { name } = await params;
  let app;
  try {
    app = await api.app(name);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }

  return (
    <main className="container">
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="eyebrow">App · 등록 {when(app.created_at)}</div>
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", marginTop: 6 }}>
            <h1 className="mono" style={{ margin: 0 }}>{app.name}</h1>
            {app.db_engine && <span className="badge" style={{ color: engineColor(app.db_engine) }}>{engineLabel(app.db_engine).toUpperCase()}</span>}
            {app.bucket && <span className="badge" style={{ color: "var(--c-bucket)" }}>BUCKET</span>}
            {app.volume_path && <span className="badge" style={{ color: "var(--c-vol)" }}>VOLUME</span>}
          </div>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          {/* TODO(next): 즉시 백업, 접속 정보 내보내기(.env / k8s Secret / compose) */}
          <button type="button" className="btn" disabled>지금 백업</button>
          <button type="button" className="btn" disabled>접속 정보 내보내기</button>
        </div>
      </div>

      <section className="kpis" aria-label="사용량" style={{ borderRadius: 8 }}>
        <div className="kpi">
          <div className="muted" style={{ fontSize: 13 }}><span className="swatch" style={{ background: "var(--c-db)" }} />DB</div>
          <div className="kpi-value" style={{ fontSize: 30 }}>{bytes(app.usage.db_bytes)}</div>
        </div>
        <div className="kpi">
          <div className="muted" style={{ fontSize: 13 }}><span className="swatch" style={{ background: "var(--c-bucket)" }} />버킷 · {app.bucket ?? "없음"}</div>
          <div className="kpi-value" style={{ fontSize: 30 }}>{bytes(app.usage.bucket_bytes)}</div>
          <div className="muted" style={{ fontSize: 12 }}>객체 {app.usage.bucket_objects?.toLocaleString() ?? "—"}개</div>
        </div>
        <div className="kpi">
          <div className="muted" style={{ fontSize: 13 }}><span className="swatch" style={{ background: "var(--c-vol)" }} />볼륨</div>
          <div className="kpi-value" style={{ fontSize: 30 }}>{bytes(app.usage.volume_bytes)}{app.volume_quota_gb ? ` / ${app.volume_quota_gb} GB` : ""}</div>
        </div>
      </section>

      <section className="panel" style={{ overflow: "hidden" }} aria-label="DB 계정">
        <div className="between panel-pad">
          <h2>DB 계정</h2>
          <button type="button" className="btn btn-primary" disabled title="TODO">+ 계정 추가</button>
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>유저</th><th>접속 허용</th><th>권한</th><th>만든 날</th><th style={{ textAlign: "right" }}>작업</th></tr></thead>
            <tbody>
              {app.db_users.length === 0 && <tr><td colSpan={5} className="muted">DB 계정 없음</td></tr>}
              {app.db_users.map((u) => (
                <tr key={u.username}>
                  <td className="mono" style={{ fontWeight: 600 }}>{u.username}</td>
                  <td className="mono">{u.host_pattern ?? "any (pg_hba)"}</td>
                  <td style={{ fontSize: 12, color: u.role === "owner" ? "var(--accent-ink)" : "var(--text2)" }}>{u.role === "owner" ? "전체 권한" : "읽기 전용"}</td>
                  <td className="mono muted">{when(u.created_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    <button type="button" className="btn" style={{ height: 36 }} disabled>비밀번호 재발급</button>{" "}
                    <button type="button" className="btn btn-danger" style={{ height: 36 }} disabled>삭제</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel" style={{ overflow: "hidden" }} aria-label="S3 액세스 키">
        <div className="between panel-pad">
          <h2>S3 액세스 키 <span className="mono muted" style={{ fontSize: 13, fontWeight: 400 }}>{app.bucket ?? ""}</span></h2>
          <button type="button" className="btn btn-primary" disabled title="TODO: RustFS 관리 API">키 발급</button>
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>액세스 키</th><th>이름</th><th>권한</th><th>만료</th><th style={{ textAlign: "right" }}>작업</th></tr></thead>
            <tbody>
              {app.access_keys.length === 0 && <tr><td colSpan={5} className="muted">발급된 키 없음</td></tr>}
              {app.access_keys.map((k) => (
                <tr key={k.access_key_id}>
                  <td className="mono">{k.access_key_id}</td>
                  <td>{k.name}</td>
                  <td style={{ fontSize: 12 }}>{k.permission}</td>
                  <td className="muted">{k.expires_at ? when(k.expires_at) : "없음"}</td>
                  <td style={{ textAlign: "right" }}><button type="button" className="btn btn-danger" style={{ height: 36 }} disabled>회수</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel panel-pad" style={{ borderColor: "var(--danger-line)", background: "var(--danger-bg)" }} aria-label="앱 삭제">
        <h2 style={{ color: "var(--danger)" }}>앱 삭제</h2>
        <p style={{ margin: "8px 0 12px", fontSize: 13, color: "var(--text2)" }}>DB, 버킷, 볼륨, 모든 계정과 키를 지워요. (TODO: 삭제 전 백업 + 이름 재입력 확인)</p>
        <button type="button" className="btn" style={{ background: "#DC2626", color: "#fff", borderColor: "transparent" }} disabled>{app.name} 삭제…</button>
      </section>

      <Link href="/">← 개요</Link>
    </main>
  );
}
