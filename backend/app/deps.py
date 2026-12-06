import hmac
import re

from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import COOKIE, verify_token
from .db import get_session
from .services import accounts


async def current_actor(
    request: Request,
    console_session: str | None = Cookie(default=None, alias=COOKIE),
    session: AsyncSession = Depends(get_session),
) -> str:
    """로그인한 관리자 이름. 세션이 없거나 만료, 계정이 지워졌거나 비밀번호가 바뀌었으면 401.
    (예전의 X-Forwarded-User 헤더는 더 이상 믿지 않는다 — 누구나 넣을 수 있음)"""
    t = verify_token(console_session)
    user = await accounts.get(session, t[0]) if t else None
    if not user or not hmac.compare_digest(t[1], accounts.session_version(user)):
        raise HTTPException(401, "로그인이 필요해요")
    request.state.role = user.role
    return user.username


_READ = ("GET", "HEAD", "OPTIONS")
_OWNER_ONLY = ("/users", "/settings")  # 계정·설정 변경은 최고관리자만 (단, /users/me/* 는 자기 것이라 누구나)
# 접속 정보 다시 만들기: 이전 비밀번호·키가 바로 끊겨 앱이 멈출 수 있다 → 최고관리자만
_OWNER_ONLY_RE = re.compile(r"^/apps/[^/]+/credentials$")
# 내 계정 보안(비밀번호·2단계 인증)은 보기 전용 계정도 바꿀 수 있다
_SELF_SECURITY = ("/users/me/password", "/users/me/totp")


async def enforce_role(request: Request, actor: str = Depends(current_actor)) -> str:
    """역할에 따라 변경 요청을 막는다: viewer 는 모든 변경, admin 은 계정·설정 변경.
    테스트처럼 current_actor 를 바꿔 끼우면 역할 정보가 없어 그대로 통과한다."""
    role = getattr(request.state, "role", None)
    if role is None or request.method in _READ:
        return actor
    if role == "viewer" and not request.url.path.startswith(_SELF_SECURITY):
        raise HTTPException(403, "보기 전용 계정이라 바꿀 수 없어요")
    path = request.url.path
    if role != "owner" and ((path.startswith(_OWNER_ONLY) and not path.startswith("/users/me/"))
                            or _OWNER_ONLY_RE.match(path)):
        raise HTTPException(403, "최고관리자만 할 수 있어요")
    return actor
