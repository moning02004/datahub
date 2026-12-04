"""관리자 로그인 세션.

- 관리자 계정은 하나: 환경변수 ADMIN_USERNAME / ADMIN_PASSWORD.
- 세션은 HttpOnly 쿠키에 담긴 서명 토큰 (base64(json{u,exp}).hmac-sha256). 서버에 세션 저장소 없음.
- SESSION_SECRET 이 비어 있으면 프로세스마다 무작위 → api 재시작 시 다시 로그인해야 한다.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from functools import lru_cache

from .config import get_settings

COOKIE = "console_session"


@lru_cache
def _secret() -> bytes:
    s = get_settings().session_secret
    return s.encode() if s else secrets.token_bytes(32)


def _sign(payload: bytes) -> str:
    return hmac.new(_secret(), payload, hashlib.sha256).hexdigest()


def make_token(username: str, now: float | None = None) -> str:
    exp = int((now or time.time()) + get_settings().session_hours * 3600)
    payload = base64.urlsafe_b64encode(json.dumps({"u": username, "exp": exp}).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload.encode())}"


def verify_token(token: str | None, now: float | None = None) -> str | None:
    if not token or token.count(".") != 1:
        return None
    payload, sig = token.split(".")
    if not hmac.compare_digest(sig, _sign(payload.encode())):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("exp", 0) < (now or time.time()):
        return None
    u = data.get("u")
    return u if isinstance(u, str) and u == get_settings().admin_username else None


def check_password(username: str, password: str) -> bool:
    s = get_settings()
    if not s.admin_password:
        return False
    ok_user = hmac.compare_digest(username.encode(), s.admin_username.encode())
    ok_pw = hmac.compare_digest(password.encode(), s.admin_password.encode())
    return ok_user and ok_pw


class Throttle:
    """로그인 실패 제한: 5분 안에 5번 틀리면 5분 잠금 (관리자 1명이라 전역으로 센다)."""

    def __init__(self, limit: int = 5, window: float = 300):
        self.limit, self.window = limit, window
        self.fails: list[float] = []

    def locked(self, now: float | None = None) -> bool:
        now = now or time.time()
        self.fails = [t for t in self.fails if now - t < self.window]
        return len(self.fails) >= self.limit

    def fail(self, now: float | None = None) -> None:
        self.fails.append(now or time.time())

    def reset(self) -> None:
        self.fails.clear()


throttle = Throttle()
