// 서버 컴포넌트 전용: 브라우저의 로그인 쿠키를 api 호출에 실어 보낸다.
import { cookies } from "next/headers";
import { api, setServerHeaders } from "./api";

const COOKIE = "console_session";

setServerHeaders(async (): Promise<Record<string, string>> => {
  const c = (await cookies()).get(COOKIE);
  return c ? { cookie: `${COOKIE}=${c.value}` } : {};
});

export { api };
