import hmac

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..auth import COOKIE, make_mfa_ticket, make_token, throttle, verify_mfa_ticket
from ..config import get_settings
from ..db import get_session
from ..deps import current_actor
from ..models import ConsoleUser
from ..services import accounts, totp

router = APIRouter(prefix="/auth")


class LoginIn(BaseModel):
    username: str
    password: str


class Me(BaseModel):
    username: str
    name: str | None = None  # 화면에 보이는 이름 (없으면 아이디)
    role: str = "owner"


class LoginOut(Me):
    mfa_required: bool = False  # True 면 세션 없음 → ticket 과 인증 앱 코드로 /auth/login/mfa
    ticket: str | None = None


class MfaIn(BaseModel):
    ticket: str = Field(max_length=512)
    code: str = Field(max_length=32)  # 인증 앱 6자리 또는 복구 코드


def set_session_cookie(response: Response, user: ConsoleUser) -> None:
    s = get_settings()
    response.set_cookie(
        COOKIE, make_token(user.username, accounts.session_version(user)), max_age=s.session_hours * 3600,
        httponly=True, samesite="lax", secure=s.cookie_secure, path="/",
    )


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, response: Response, session: AsyncSession = Depends(get_session)):
    if throttle.locked():
        raise HTTPException(429, "로그인 시도가 너무 많아요. 5분 뒤에 다시 시도하세요")
    user = await accounts.authenticate(session, body.username[:64], body.password[:accounts.MAX_PASSWORD])
    if not user:
        throttle.fail()
        await audit.record(session, body.username[:64] or "-", "auth.login", "console", ok=False)
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않아요")
    throttle.reset()
    if user.totp_secret:  # 2단계 인증: 코드 확인 전에는 세션을 주지 않는다
        return LoginOut(username=user.username, mfa_required=True,
                        ticket=make_mfa_ticket(user.username, accounts.session_version(user)))
    return await _finish(session, response, user)


async def _finish(session: AsyncSession, response: Response, user: ConsoleUser, **detail) -> LoginOut:
    user.last_login_at = func.now()
    await session.commit()
    await session.refresh(user)
    name = user.username
    set_session_cookie(response, user)
    await audit.record(session, name, "auth.login", "console", **detail)
    return LoginOut(username=name, name=user.name, role=user.role)


@router.post("/login/mfa", response_model=LoginOut)
async def login_mfa(body: MfaIn, response: Response, session: AsyncSession = Depends(get_session)):
    """로그인 2단계: 비밀번호 확인 때 받은 ticket(5분) + 인증 앱 코드 또는 복구 코드(한 번만)."""
    if throttle.locked():
        raise HTTPException(429, "로그인 시도가 너무 많아요. 5분 뒤에 다시 시도하세요")
    t = verify_mfa_ticket(body.ticket)
    user = await accounts.get(session, t[0]) if t else None
    if not user or not user.totp_secret or not hmac.compare_digest(t[1], accounts.session_version(user)):
        raise HTTPException(401, "로그인 시간이 지났어요. 처음부터 다시 로그인하세요")
    step = totp.verify(user.totp_secret, body.code, user.totp_last_step)
    if step is not None:
        user.totp_last_step = step
        return await _finish(session, response, user, mfa="totp")
    rest = totp.use_recovery_code(user.recovery_codes, body.code)
    if rest is not None:
        user.recovery_codes = rest
        return await _finish(session, response, user, mfa="recovery", recovery_left=totp.recovery_left(rest))
    throttle.fail()
    await audit.record(session, user.username, "auth.login", "console", ok=False, error="2단계 코드 틀림")
    raise HTTPException(401, "코드가 맞지 않아요")


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")


@router.get("/me", response_model=Me)
async def me(user: str = Depends(current_actor), session: AsyncSession = Depends(get_session)):
    u = await accounts.get(session, user)
    return Me(username=user, name=u.name if u else None, role=u.role if u else "owner")
