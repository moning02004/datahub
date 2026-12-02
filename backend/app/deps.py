from fastapi import Cookie, HTTPException

from .auth import COOKIE, verify_token


async def current_actor(console_session: str | None = Cookie(default=None, alias=COOKIE)) -> str:
    """로그인한 관리자 이름. 세션이 없거나 만료면 401.
    (예전의 X-Forwarded-User 헤더는 더 이상 믿지 않는다 — 누구나 넣을 수 있음)"""
    user = verify_token(console_session)
    if not user:
        raise HTTPException(401, "로그인이 필요해요")
    return user
