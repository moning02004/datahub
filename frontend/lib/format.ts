export function bytes(n: number | null | undefined): string {
  if (n == null) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${units[i]}`;
}

export function when(iso: string): string {
  return new Date(iso).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" });
}

export const engineColor = (e: string | null) => (e === "mysql" ? "var(--c-db)" : "var(--c-bucket)");
export const engineLabel = (e: string | null) => (e === "mysql" ? "MySQL" : e === "postgres" ? "Postgres" : "—");
