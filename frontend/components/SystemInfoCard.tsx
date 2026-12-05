"use client";

import { useEffect, useState } from "react";
import type { SystemInfo } from "@/lib/types";

/** 설정 화면: 보안 점검 + 시스템 정보 (읽기 전용 — 바꾸려면 .env 수정 후 재배포) */
export default function SystemInfoCard({ info }: { info: SystemInfo }) {
  // HTTPS 로 접속 중인데 COOKIE_SECURE=false 면 세션 쿠키가 평문 연결에도 실린다 (브라우저에서만 알 수 있음)
  const [https, setHttps] = useState(false);
  useEffect(() => { setHttps(window.location.protocol === "https:"); }, []);
  const issues = [...(info.security ?? [])];
  if (https && !info.cookie_secure) issues.push("HTTPS 로 접속 중인데 COOKIE_SECURE=false 예요: .env 에 COOKIE_SECURE=true 를 넣으세요");

  const rows: [string, string, string?][] = [
    ["배포 버전", info.version],
    ["Postgres", `${info.public_host}:${info.pg_port}`, "앱에 내려주는 접속 주소"],
    ["MySQL", `${info.public_host}:${info.mysql_port}`, "앱에 내려주는 접속 주소"],
    ["MySQL 앱 계정 허용 대역", info.app_host_pattern, "새로 만드는 MySQL 계정에 쓰여요"],
    ["S3 주소", info.s3_endpoint, `리전 ${info.s3_region} · 공개 URL·서명 URL 에도 쓰여요`],
    ["로그인 유지", `${info.session_hours}시간`],
    ["보안 쿠키 (COOKIE_SECURE)", info.cookie_secure ? "켜짐 (HTTPS 전용)" : "꺼짐"],
  ];

  return (
    <>
      <section className="card">
        <div className="card-header">
          <div>
            <h2>보안 점검</h2>
            <p>배포 설정에서 고칠 것을 알려 줘요. 화면을 열 때마다 다시 점검해요.</p>
          </div>
        </div>
        <div className="card-body" style={{ display: "grid", gap: 8 }}>
          {info.security === null && (
            <div className="notice" role="status"><div>일부 항목을 시간 안에 점검하지 못했어요. 잠시 뒤 새로 고침해 보세요.</div></div>
          )}
          {issues.length === 0 && info.security !== null && (
            <div className="notice notice-ok" role="status"><div>고칠 것이 없어요.</div></div>
          )}
          {issues.map((m) => <div key={m} className="notice notice-warn" role="alert"><div>{m}</div></div>)}
          {issues.length > 0 && <div className="small muted">.env 를 고친 뒤 배포 도구에서 다시 배포하면 적용돼요.</div>}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2>시스템 정보</h2>
            <p>.env 로 정하는 값이라 여기서는 보기만 해요. 바꾸려면 .env 를 고치고 다시 배포하세요.</p>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <tbody>
              {rows.map(([k, v, hint]) => (
                <tr key={k}>
                  <td className="muted" style={{ width: 220 }}>{k}</td>
                  <td>
                    <span className={k.startsWith("로그인") || k.startsWith("보안") ? "" : "mono"}>{v}</span>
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
