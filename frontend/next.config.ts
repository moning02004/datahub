import type { NextConfig } from "next";

const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  // 브라우저는 /api/* 로만 호출 → Next 서버가 내부망의 FastAPI 로 전달 (API 포트는 외부에 열지 않음)
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API}/:path*` }];
  },
};

export default nextConfig;
