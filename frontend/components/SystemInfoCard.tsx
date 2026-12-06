"use client";

import { useEffect, useState } from "react";
import { bytes, measured, sumOrNull } from "@/lib/format";
import type { BucketListItem, DatabaseItem, SystemInfo } from "@/lib/types";

/** 설정 화면: 보안 점검 + 시스템 정보 (읽기 전용 — 바꾸려면 .env 수정 후 재배포) */
export default function SystemInfoCard({ info, outside }: {
  info: SystemInfo; outside: { dbs: DatabaseItem[] | null; buckets: BucketListItem[] | null };
}) {
  // HTTPS 로 접속 중인데 COOKIE_SECURE=false 면 세션 쿠키가 평문 연결에도 실린다 (브라우저에서만 알 수 있음)
  const [https, setHttps] = useState(false);
  useEffect(() => { setHttps(window.location.protocol === "https:"); }, []);
  const issues = [...(info.security ?? [])];
  if (https && !info.cookie_secure) issues.push("HTTPS 로 접속 중인데 COOKIE_SECURE=false 예요: .env 에 COOKIE_SECURE=true 를 넣으세요");

  const rows: [string, string, string?][] = [
    ["배포 버전", info.version],
    ["Postgres (앱 접속)", `${info.public_host}:${info.pg_port}`],
    ["MySQL (앱 접속)", `${info.public_host}:${info.mysql_port}`],
    ["MySQL 앱 계정 허용 대역", info.app_host_pattern],
    ["S3 주소", info.s3_endpoint, `리전 ${info.s3_region}`],
    ["RustFS 콘솔", info.rustfs_console || "—"],
    ["콘솔 밖 DB", outside.dbs === null ? "확인 불가" : outside.dbs.length === 0 ? "없음"
      : `${outside.dbs.length}개 · ${bytes(outside.dbs.reduce((a, d) => a + d.bytes, 0))}`,
      outside.dbs?.length ? outside.dbs.map((d) => d.name).join(", ") : undefined],
    ["콘솔 밖 버킷", outside.buckets === null ? "확인 불가" : outside.buckets.length === 0 ? "없음"
      : `${outside.buckets.length}개 · ${measured(sumOrNull(...outside.buckets.map((b) => b.bytes)))}`,
      outside.buckets?.length ? outside.buckets.map((b) => b.name).join(", ") : undefined],
    ["로그인 유지", `${info.session_hours}시간`],
    ["보안 쿠키 (COOKIE_SECURE)", info.cookie_secure ? "켜짐 (HTTPS 전용)" : "꺼짐"],
  ];

  return (
    <>
      <section className="card">
        <div className="card-header">
          <div><h2>보안 점검</h2></div>
        </div>
        <div className="card-body" style={{ display: "grid", gap: 8 }}>
          {info.security === null && (
            <div className="notice" role="status"><div>일부 항목을 시간 안에 점검하지 못했어요. 잠시 뒤 새로 고침해 보세요.</div></div>
          )}
          {issues.length === 0 && info.security !== null && (
            <div className="notice notice-ok" role="status"><div>고칠 것이 없어요.</div></div>
          )}
          {issues.map((m) => <div key={m} className="notice notice-warn" role="alert"><div>{m}</div></div>)}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div><h2>시스템 정보</h2></div>
        </div>
        <div className="table-wrap">
          <table>
            <tbody>
              {rows.map(([k, v, hint]) => (
                <tr key={k}>
                  <td className="muted" style={{ width: 220 }}>{k}</td>
                  <td>
                    <span className={k.startsWith("로그인") || k.startsWith("보안") || k.startsWith("콘솔 밖") ? "" : "mono"}>{v}</span>
                    {hint && <span className="hint" style={{ marginLeft: 10 }}>{hint}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
