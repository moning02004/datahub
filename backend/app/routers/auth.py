from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..auth import COOKIE, make_token, throttle
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import ConsoleUser
from ..services import accounts

router = APIRouter(prefix="/auth")


class LoginIn(BaseModel):
    username: str
    password: str


class Me(BaseModel):
    username: str
    name: str | None = None  # 화면에 보이는 이름 (없으면 아이디)
    role: str = "owner"


def set_session_cookie(response: Response, user: ConsoleUser) -> None:
    s = get_settings()
    response.set_cookie(
        COOKIE, make_token(user.username, accounts.fingerprint(user.password_hash)), max_age=s.session_hours * 3600,
        httponly=True, samesite="lax", secure=s.cookie_secure, path="/",
    )


@router.post("/login", response_model=Me)
async def login(body: LoginIn, response: Response, session: AsyncSession = Depends(get_session)):
    if throttle.locked():
        raise HTTPException(429, "로그인 시도가 너무 많아요. 5분 뒤에 다시 시도하세요")
    user = await accounts.authenticate(session, body.username[:64], body.password[:accounts.MAX_PASSWORD])
    if not user:
        throttle.fail()
        await audit.record(session, body.username[:64] or "-", "auth.login", "console", ok=False)
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않아요")
    throttle.reset()
    user.last_login_at = func.now()
    await session.commit()
    await session.refresh(user)
    name = user.username
    set_session_cookie(response, user)
    await audit.record(session, name, "auth.login", "console")
    return Me(username=name, name=user.name, role=user.role)


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")


@router.get("/me", response_model=Me)
async def me(user: str = Depends(current_actor), session: AsyncSession = Depends(get_session)):
    u = await accounts.get(session, user)
    return Me(username=user, name=u.name if u else None, role=u.role if u else "owner")
