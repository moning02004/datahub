export function bytes(n: number | null | undefined): string {
  if (n == null) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${units[i]}`;
}

/** 크기 표시. 서버가 null 을 주면 "측정 불가" (서비스 중단·시간 초과 — 0 B 와 구분). */
export function measured(n: number | null | undefined): string {
  return n == null ? "측정 불가" : bytes(n);
}

/** 여러 값의 합. 하나라도 측정 불가면 null */
export function sumOrNull(...xs: (number | null | undefined)[]): number | null {
  return xs.some((x) => x == null) ? null : xs.reduce<number>((a, x) => a + (x as number), 0);
}

export function when(iso: string, seconds = false): string {
  return new Date(iso).toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: seconds ? "medium" : "short" });
}

/** "3분 전" 같은 상대 시간 */
export function ago(iso: string): string {
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "방금";
  if (s < 3600) return `${Math.floor(s / 60)}분 전`;
  if (s < 86400) return `${Math.floor(s / 3600)}시간 전`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)}일 전`;
  return new Date(iso).toLocaleDateString("ko-KR");
}

export const engineColor = (e: string | null) => (e === "mysql" ? "var(--c-db)" : "var(--c-bucket)");
export const engineLabel = (e: string | null) => (e === "mysql" ? "MySQL" : e === "postgres" ? "PostgreSQL" : "—");

/** 감사 로그 action → 사람이 읽는 말 */
const ACTIONS: Record<string, string> = {
  "app.create": "앱 등록", "auth.login": "로그인", "db.restore": "덤프 복원",
  "database.create": "데이터베이스 추가", "dbuser.grants": "DB 권한 변경",
  "dbuser.create": "DB 계정 추가", "dbuser.reset_password": "DB 비밀번호 재발급", "dbuser.delete": "DB 계정 삭제",
  "key.issue": "액세스 키 발급", "key.revoke": "액세스 키 회수",
  "bucket.create": "버킷 생성", "bucket.download": "파일 열기·내려받기",
  "object.upload": "파일 업로드", "object.delete": "파일 삭제", "bucket.access": "버킷 공개 설정 변경", "bucket.presign": "임시 공개 링크 발급",
};
export const actionLabel = (a: string) => ACTIONS[a] ?? a;
