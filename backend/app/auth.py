"""관리자 로그인 세션.

- 계정은 콘솔 DB console_users (services/accounts.py). 첫 계정은 .env ADMIN_USERNAME / ADMIN_PASSWORD.
- 세션은 HttpOnly 쿠키에 담긴 서명 토큰 (base64(json{u,v,exp}).hmac-sha256). v = 비밀번호 해시 지문 →
  비밀번호를 바꾸거나 계정을 지우면 그 계정의 세션은 더 이상 통과하지 못한다 (deps.current_actor 가 DB 와 비교).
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


def make_token(username: str, version: str = "", now: float | None = None) -> str:
    exp = int((now or time.time()) + get_settings().session_hours * 3600)
    payload = base64.urlsafe_b64encode(json.dumps({"u": username, "v": version, "exp": exp}).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload.encode())}"


def verify_token(token: str | None, now: float | None = None) -> tuple[str, str] | None:
    """서명·만료가 맞으면 (계정 이름, 비밀번호 지문). 계정이 지금도 있는지·지문이 맞는지는 deps.current_actor 가 본다."""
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
    u, v = data.get("u"), data.get("v", "")
    return (u, v) if isinstance(u, str) and isinstance(v, str) else None


MFA_TICKET_SECONDS = 300


def make_mfa_ticket(username: str, version: str, now: float | None = None) -> str:
    """비밀번호는 맞았고 2단계 코드를 기다리는 로그인 (5분). 세션 토큰과 섞이지 않게 서명에 "mfa:" 를 붙인다."""
    exp = int((now or time.time()) + MFA_TICKET_SECONDS)
    payload = base64.urlsafe_b64encode(json.dumps({"u": username, "v": version, "exp": exp}).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(b'mfa:' + payload.encode())}"


def verify_mfa_ticket(ticket: str | None, now: float | None = None) -> tuple[str, str] | None:
    if not ticket or ticket.count(".") != 1:
        return None
    payload, sig = ticket.split(".")
    if not hmac.compare_digest(sig, _sign(b"mfa:" + payload.encode())):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("exp", 0) < (now or time.time()):
        return None
    u, v = data.get("u"), data.get("v", "")
    return (u, v) if isinstance(u, str) and isinstance(v, str) else None


class Throttle:
    """로그인 실패 제한: 5분 안에 5번 틀리면 5분 잠금 (관리자 몇 명뿐이라 전역으로 센다)."""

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
