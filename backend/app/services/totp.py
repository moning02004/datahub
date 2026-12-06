"""2단계 인증: TOTP (RFC 6238, 인증 앱의 30초짜리 6자리 코드) + 복구 코드.

- 비밀키는 콘솔 DB console_users.totp_secret (코드를 검증하려면 원문이 필요하다. 비밀번호 없이는 쓸 수 없다)
- 같은 코드를 두 번 못 쓰게 마지막으로 쓴 시간 칸(totp_last_step)보다 큰 칸만 받는다 (재전송 방지)
- 시계 오차는 앞뒤 1칸(±30초)까지
- 복구 코드: 10개, 한 번 쓰면 없어진다. 무작위 값이라 sha256 해시만 저장
"""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

import segno

STEP = 30
DIGITS = 6
WINDOW = 1
RECOVERY_COUNT = 10
ISSUER = "Data Console"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    s = secret.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def code_at(secret: str, step: int) -> str:
    h = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10**DIGITS
    return str(n).zfill(DIGITS)


def verify(secret: str, code: str, last_step: int | None = None, now: float | None = None) -> int | None:
    """맞으면 쓴 시간 칸(다음에 last_step 으로 저장), 틀리거나 이미 쓴 코드면 None."""
    code = "".join(c for c in code if c.isdigit())
    if len(code) != DIGITS:
        return None
    cur = int((now if now is not None else time.time()) // STEP)
    for step in range(cur - WINDOW, cur + WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def uri(secret: str, username: str) -> str:
    label = quote(f"{ISSUER}:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def qr_svg(text: str) -> str:
    """인증 앱으로 찍을 QR (SVG 문자열). 다크 테마에서도 카메라가 읽게 흰 바탕에 검은 점으로 고정.
    omitsize: 고정 width/height 대신 viewBox → 화면의 상자 크기에 맞춰 줄어든다
    (고정 크기면 URI 길이에 따라 220px 이 넘어 상자 밖이 잘린다 — 실제로 겪음)"""
    return segno.make(text, error="m").svg_inline(scale=4, border=3, dark="#000", light="#fff", omitsize=True)


def _norm(code: str) -> str:
    return "".join(c for c in code.lower() if c.isalnum())


def _hash(code: str) -> str:
    return hashlib.sha256(_norm(code).encode()).hexdigest()


def new_recovery_codes() -> tuple[list[str], str]:
    """(사용자에게 한 번 보여 줄 코드들, 저장할 해시 JSON)"""
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_COUNT)]
    return codes, json.dumps([_hash(c) for c in codes])


def use_recovery_code(stored: str | None, code: str) -> str | None:
    """맞으면 그 코드를 뺀 해시 JSON, 틀리면 None."""
    if not stored or len(_norm(code)) != 12:
        return None
    hashes = json.loads(stored)
    h = _hash(code)
    for i, x in enumerate(hashes):
        if hmac.compare_digest(x, h):
            return json.dumps(hashes[:i] + hashes[i + 1:])
    return None


def recovery_left(stored: str | None) -> int:
    return len(json.loads(stored)) if stored else 0
