"use client";

import { useCallback, useEffect, useRef, useState, useTransition } from "react";
import type { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { OpStep } from "@/lib/types";
import { IconCheck, IconX } from "./Icons";

const POLL_MS = 500;
const SLOW_MS = 3000; // 이보다 오래 걸린 단계는 강조 (느린 곳이 한눈에 보이게)

/** crypto.randomUUID 는 HTTPS·localhost 에서만 있다 → 내부망 http 접속도 되게 getRandomValues 로 */
function newOpId() {
  const b = new Uint8Array(12);
  crypto.getRandomValues(b);
  return "op-" + Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

export const fmtMs = (ms: number) => (ms < 1000 ? `${Math.max(0, Math.round(ms))}ms` : `${(ms / 1000).toFixed(1)}초`);

/**
 * 생성 요청의 진행 단계. run(opId => api.addX(..., opId)) 로 요청을 보내면 기다리는 동안 api.op 를 폴링한다.
 * refreshPage(router): 생성 뒤 화면 새로 고침(서버 컴포넌트가 사용량을 다시 잼)도 한 단계로 보여 준다.
 */
export function useOpProgress() {
  const [steps, setSteps] = useState<OpStep[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [running, setRunning] = useState(false);
  const [refreshing, startRefresh] = useTransition();
  const [refresh, setRefresh] = useState<{ started: number; ms: number | null } | null>(null);
  const current = useRef<string | null>(null);
  const applied = useRef(0); // 늦게 도착한 이전 폴링 응답이 최신 상태를 덮지 않게

  useEffect(() => () => { current.current = null; }, []);

  useEffect(() => {
    if (!refreshing && refresh && refresh.ms === null) setRefresh({ ...refresh, ms: performance.now() - refresh.started });
  }, [refreshing, refresh]);

  const reset = useCallback(() => {
    current.current = null;
    setSteps([]); setElapsed(0); setRunning(false); setRefresh(null);
  }, []);

  const run = useCallback(async <T,>(fn: (opId: string) => Promise<T>): Promise<T> => {
    const id = newOpId();
    current.current = id;
    applied.current = 0;
    setSteps([]); setElapsed(0); setRunning(true); setRefresh(null);
    const started = performance.now();
    let seq = 0;
    let stop = false;
    const fetchOnce = async () => {
      const mine = ++seq;
      try {
        const p = await api.op(id);
        if (current.current === id && mine > applied.current) { applied.current = mine; setSteps(p.steps); }
      } catch { /* 아직 등록 전(404)이거나 일시 오류 — 다음 폴링에서 */ }
    };
    void (async () => {
      while (!stop && current.current === id) {
        await new Promise((r) => setTimeout(r, POLL_MS));
        if (stop || current.current !== id) break;
        setElapsed(performance.now() - started);
        await fetchOnce();
      }
    })();
    try {
      return await fn(id);
    } finally {
      stop = true;
      await fetchOnce(); // 마지막 상태 (성공·실패 단계까지)
      if (current.current === id) { setElapsed(performance.now() - started); setRunning(false); }
    }
  }, []);

  const refreshPage = useCallback((router: ReturnType<typeof useRouter>) => {
    setRefresh({ started: performance.now(), ms: null });
    startRefresh(() => router.refresh());
  }, []);

  const all: OpStep[] = refresh
    ? [...steps, { label: "화면 새로 고침 (사용량 다시 재기)", status: refresh.ms === null ? "running" : "ok", ms: refresh.ms ?? 0 }]
    : steps;
  return { steps: all, elapsed, running, run, reset, refreshPage, refreshing: refresh !== null && refresh.ms === null };
}

/** 끝난 작업의 단계를 접어서 (결과·시크릿 화면 아래). 단계가 없으면 아무것도 안 그린다 */
export function OpStepsDetails({ steps, elapsed, title = "만든 과정" }: { steps: OpStep[]; elapsed: number; title?: string }) {
  if (steps.length === 0) return null;
  return (
    <details>
      <summary className="small muted" style={{ cursor: "pointer" }}>{title} · 총 {fmtMs(elapsed)}</summary>
      <div style={{ marginTop: 12 }}><OpSteps steps={steps} running={false} elapsed={elapsed} /></div>
    </details>
  );
}

const STATUS_WORD = { running: "진행 중…", ok: "완료", failed: "실패" } as const;

/** 진행 단계 목록. 진행 중인 단계는 돌아가는 표시, 오래 걸린 단계(3초+)는 경고색.
 * compact: 큰 단계만(세부 단계 숨김) + "진행 중…/완료/실패" 글자 — 진행 모달용 */
export function OpSteps({ steps: all, running, elapsed, compact }: { steps: OpStep[]; running: boolean; elapsed: number; compact?: boolean }) {
  const steps = compact ? all.filter((s) => !s.depth) : all;
  if (!running && steps.length === 0) return null;
  return (
    <div className="op-steps" aria-live="polite" aria-label="진행 단계">
      <ol>
        {steps.length === 0 && (
          <li className="op-step op-running"><span className="op-icon"><span className="op-spinner" /></span><span className="op-label">요청 보내는 중…</span></li>
        )}
        {steps.map((s, i) => (
          <li key={i} className={`op-step op-${s.status}${s.status !== "running" && s.ms >= SLOW_MS ? " op-slow" : ""}${s.depth ? " op-sub" : ""}`}
            style={s.depth ? { paddingLeft: 28 * s.depth } : undefined}>
            <span className="op-icon">
              {s.status === "running" ? <span className="op-spinner" /> : s.status === "ok" ? <IconCheck size={12} /> : <IconX size={12} />}
            </span>
            <span className="op-label">{s.label}</span>
            {compact && <span className={`op-word op-word-${s.status}`}>{STATUS_WORD[s.status]}</span>}
            {(s.status !== "running" || s.ms > 0) && <span className="op-ms num">{fmtMs(s.ms)}</span>}
          </li>
        ))}
      </ol>
      <div className="xs muted num">{running ? "진행 중" : "끝"} · 총 {fmtMs(elapsed)}</div>
    </div>
  );
}
