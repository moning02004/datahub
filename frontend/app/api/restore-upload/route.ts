import { NAME_RE, streamToApi } from "@/lib/stream-proxy";

// 덤프 업로드 → api 로 스트리밍. 정적 경로라 /api/* rewrite 보다 먼저 매칭된다.
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  const q = new URL(req.url).searchParams;
  const app = q.get("app") ?? "";
  if (!NAME_RE.test(app)) return Response.json({ detail: "잘못된 앱 이름" }, { status: 400 });
  return streamToApi(req, "POST", `/apps/${app}/restore`, { mode: q.get("mode"), filename: q.get("filename"), confirm: q.get("confirm"), database: q.get("database") });
}
