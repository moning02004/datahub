import { BUCKET_RE, NAME_RE, streamToApi } from "@/lib/stream-proxy";

// 버킷 파일 업로드 → api 로 스트리밍 (브라우저 → RustFS 직접 업로드는 CORS 설정이 필요해 쓰지 않음)
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function PUT(req: Request): Promise<Response> {
  const q = new URL(req.url).searchParams;
  const app = q.get("app") ?? "";
  const bucket = q.get("bucket") ?? "";
  if (!NAME_RE.test(app) || !BUCKET_RE.test(bucket)) return Response.json({ detail: "잘못된 앱/버킷" }, { status: 400 });
  return streamToApi(req, "PUT", `/apps/${app}/buckets/${bucket}/objects`, { key: q.get("key"), overwrite: q.get("overwrite") });
}
