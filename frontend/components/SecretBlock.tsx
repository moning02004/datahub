"use client";

import { useState } from "react";
import { IconCheck, IconCopy } from "./Icons";

/** 비밀번호·시크릿이 든 접속 정보를 한 번만 보여준다. 기본은 가림. */
export default function SecretBlock({ env, title = "접속 정보 (.env)" }: { env: Record<string, string>; title?: string }) {
  const [reveal, setReveal] = useState(false);
  const [copied, setCopied] = useState(false);
  const secret = (k: string) => /PASSWORD|SECRET|DATABASE_URL/.test(k);
  const mask = (k: string, v: string) =>
    reveal || !secret(k) ? v : k.startsWith("DATABASE_URL") ? v.replace(/:\/\/([^:]+):[^@]+@/, "://$1:••••••••@") : "••••••••••••";
  const text = Object.entries(env).map(([k, v]) => `${k}=${v}`).join("\n");

  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="between">
        <span className="label">{title}</span>
        <div className="inline" style={{ gap: 4 }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setReveal((v) => !v)}>{reveal ? "가리기" : "보기"}</button>
          <button type="button" className="btn btn-sm" onClick={() => { navigator.clipboard.writeText(text); setCopied(true); }}>
            {copied ? <><IconCheck size={14} /> 복사됨</> : <><IconCopy size={14} /> 복사</>}
          </button>
        </div>
      </div>
      <pre className="code">{Object.entries(env).map(([k, v]) => `${k}=${mask(k, v)}`).join("\n")}</pre>
      <div className="notice notice-warn">비밀번호와 시크릿은 이 창을 닫으면 다시 볼 수 없어요. 잃어버리면 재발급하세요.</div>
    </div>
  );
}
