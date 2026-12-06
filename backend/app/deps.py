import hmac

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import COOKIE, verify_token
from .db import get_session
from .services import accounts


async def current_actor(
    console_session: str | None = Cookie(default=None, alias=COOKIE),
    session: AsyncSession = Depends(get_session),
) -> str:
    """로그인한 관리자 이름. 세션이 없거나 만료, 계정이 지워졌거나 비밀번호가 바뀌었으면 401.
    (예전의 X-Forwarded-User 헤더는 더 이상 믿지 않는다 — 누구나 넣을 수 있음)"""
    t = verify_token(console_session)
    user = await accounts.get(session, t[0]) if t else None
    if not user or not hmac.compare_digest(t[1], accounts.fingerprint(user.password_hash)):
        raise HTTPException(401, "로그인이 필요해요")
    return user.username
