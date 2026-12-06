"""콘솔 로그인 계정 (console_users).

- 비밀번호는 scrypt(표준 라이브러리) 해시만 저장한다. 사용자가 정하는 값이라 12자 이상.
- 첫 계정: 계정이 하나도 없을 때 .env ADMIN_USERNAME/ADMIN_PASSWORD 로 로그인하면 그 계정을 만든다.
  그 뒤로 .env 의 ADMIN_PASSWORD 는 쓰이지 않는다 (설정 화면에서 바꾼다).
- 비밀번호를 잊었을 때: .env 에 ADMIN_PASSWORD_RESET=true 를 넣고 다시 배포 → ADMIN_USERNAME 계정이
  .env 비밀번호로 로그인되며 그 비밀번호로 바뀐다 (계정이 지워졌으면 다시 만든다). 복구한 뒤 끈다.
- 세션 토큰에는 비밀번호 해시·2단계 인증 비밀키의 지문(v)을 넣는다 → 비밀번호를 바꾸거나 2단계 인증을 켜고 끄거나
  계정을 지우면 그 계정의 다른 세션은 끊긴다.
- ADMIN_PASSWORD_RESET 복구는 그 계정의 2단계 인증도 끈다 (휴대폰을 잃은 마지막 최고관리자가 들어올 수 있게).
"""

import base64
import hashlib
import hmac
import re
import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..models import ConsoleUser

ROLES = ("owner", "admin", "viewer")  # 최고관리자(계정·설정까지) | 중간관리자(앱·리소스) | 보기 전용
MIN_PASSWORD = 12
MAX_PASSWORD = 128
USERNAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,31}$")
_N, _R, _P = 2**14, 8, 1  # scrypt 비용 (메모리 16MB)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(h)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, h = stored.split("$")
        if algo != "scrypt":
            return False
        want = base64.b64decode(h)
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(want))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


def fingerprint(stored: str) -> str:
    """세션 토큰에 넣는 지문 (값이 바뀌면 달라진다)."""
    return hashlib.sha256(stored.encode()).hexdigest()[:16]


def session_version(user: ConsoleUser) -> str:
    """세션 토큰의 v: 비밀번호 해시 + 2단계 인증 비밀키 → 둘 중 하나가 바뀌면 이전 세션은 끊긴다."""
    return fingerprint(user.password_hash + "|" + (user.totp_secret or ""))


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"비밀번호는 {MIN_PASSWORD}자 이상이어야 해요"
    if len(password) > MAX_PASSWORD:
        return f"비밀번호는 {MAX_PASSWORD}자 이하여야 해요"
    return None


async def get(session: AsyncSession, username: str) -> ConsoleUser | None:
    return await session.scalar(select(ConsoleUser).where(ConsoleUser.username == username))


async def authenticate(session: AsyncSession, username: str, password: str) -> ConsoleUser | None:
    """맞으면 계정 (첫 계정 만들기·비밀번호 복구 포함, commit 은 여기서). 틀리면 None."""
    s = get_settings()
    env_match = bool(s.admin_password) and hmac.compare_digest(username.encode(), s.admin_username.encode()) \
        and hmac.compare_digest(password.encode(), s.admin_password.encode())
    user = await get(session, username)
    if env_match and (s.admin_password_reset
                      or (user is None and not await session.scalar(select(func.count()).select_from(ConsoleUser)))):
        h = await run_in_threadpool(hash_password, password)
        if user is None:
            user = ConsoleUser(username=username, password_hash=h, role="owner")
            session.add(user)
        else:
            user.role = "owner"  # 복구한 계정은 최고관리자로 (역할을 잘못 내려 잠긴 경우도 풀리게)
            user.totp_secret = user.totp_last_step = user.recovery_codes = None  # 2단계 인증도 끈다 (휴대폰 분실)
            if not await run_in_threadpool(verify_password, password, user.password_hash):
                user.password_hash = h
                user.password_changed_at = func.now()
        await session.commit()
        await session.refresh(user)
        return user
    if user is None:
        await run_in_threadpool(hash_password, password)  # 없는 계정도 비슷한 시간이 걸리게
        return None
    return user if await run_in_threadpool(verify_password, password, user.password_hash) else None
