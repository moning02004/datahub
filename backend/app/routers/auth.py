from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..auth import COOKIE, check_password, make_token, throttle
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor

router = APIRouter(prefix="/auth")


class LoginIn(BaseModel):
    username: str
    password: str


class Me(BaseModel):
    username: str


@router.post("/login", response_model=Me)
async def login(body: LoginIn, response: Response, session: AsyncSession = Depends(get_session)):
    s = get_settings()
    if not s.admin_password:
        raise HTTPException(503, "관리자 비밀번호(ADMIN_PASSWORD)가 설정되지 않았어요")
    if throttle.locked():
        raise HTTPException(429, "로그인 시도가 너무 많아요. 5분 뒤에 다시 시도하세요")
    if not check_password(body.username, body.password):
        throttle.fail()
        await audit.record(session, body.username[:64] or "-", "auth.login", "console", ok=False)
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않아요")
    throttle.reset()
    response.set_cookie(
        COOKIE, make_token(s.admin_username), max_age=s.session_hours * 3600,
        httponly=True, samesite="lax", secure=s.cookie_secure, path="/",
    )
    await audit.record(session, s.admin_username, "auth.login", "console")
    return Me(username=s.admin_username)


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")


@router.get("/me", response_model=Me)
async def me(user: str = Depends(current_actor)):
    return Me(username=user)
