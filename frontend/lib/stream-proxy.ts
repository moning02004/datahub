// 큰 요청 본문(덤프·파일 업로드)을 메모리에 쌓지 않고 api 로 흘려보낸다. 라우트 핸들러(서버) 전용.
// next.config 의 /api/* rewrite 는 본문을 복제해 두고 10MB 에서 잘라 버려 큰 파일에 쓸 수 없다.
import http from "node:http";
import https from "node:https";
import { Readable } from "node:stream";

const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
// api 로 넘길 요청 헤더 (로그인 쿠키, 크기, 파일 형식)
const FORWARD = ["cookie", "content-length", "x-file-type", "x-console-request"];

export async function streamToApi(req: Request, method: "POST" | "PUT", path: string, query: Record<string, string | null>): Promise<Response> {
  if (!req.body) return Response.json({ detail: "빈 파일이에요" }, { status: 400 });
  const target = new URL(path, API);
  for (const [k, v] of Object.entries(query)) if (v != null) target.searchParams.set(k, v);
  const headers: Record<string, string> = { "content-type": "application/octet-stream" };
  for (const h of FORWARD) {
    const v = req.headers.get(h);
    if (v) headers[h] = v;
  }
  return new Promise<Response>((resolve) => {
    const client = target.protocol === "https:" ? https : http;
    const up = client.request(target, { method, headers }, (res) => {
      const chunks: Buffer[] = [];
      res.on("data", (c: Buffer) => chunks.push(c));
      res.on("end", () => resolve(new Response(res.statusCode === 204 ? null : Buffer.concat(chunks), {
        status: res.statusCode ?? 502,
        headers: { "content-type": res.headers["content-type"] ?? "application/json" },
      })));
    });
    // 업로드는 오래 걸릴 수 있으므로 타임아웃을 두지 않는다
    up.on("error", (e) => resolve(Response.json({ detail: `api 연결 실패: ${e.message}` }, { status: 502 })));
    const body = Readable.fromWeb(req.body as import("node:stream/web").ReadableStream);
    body.on("error", () => up.destroy());
    body.pipe(up);
  });
}

export const NAME_RE = /^[a-z][a-z0-9-]{1,31}$/;
export const BUCKET_RE = /^[a-z][a-z0-9-]{1,31}-[a-z0-9][a-z0-9-]{0,20}$/;
