"""콘솔 로그인 계정 관리 (설정 화면): 목록·추가·삭제·내 비밀번호 바꾸기 (services/accounts.py)."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..db import get_session
from ..deps import current_actor
from ..models import ConsoleUser
from ..schemas import ConsoleUserCreate, ConsoleUserOut, PasswordChange
from ..services import accounts
from .auth import set_session_cookie

router = APIRouter(prefix="/users", tags=["users"])


def _out(u: ConsoleUser, me: str) -> ConsoleUserOut:
    return ConsoleUserOut(username=u.username, created_at=u.created_at, password_changed_at=u.password_changed_at,
                          me=u.username == me)


@router.get("", response_model=list[ConsoleUserOut])
async def list_users(session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)):
    return [_out(u, actor) for u in await session.scalars(select(ConsoleUser).order_by(ConsoleUser.id))]


@router.post("", response_model=ConsoleUserOut, status_code=201)
async def add_user(body: ConsoleUserCreate, session: AsyncSession = Depends(get_session),
                   actor: str = Depends(current_actor)):
    if not accounts.USERNAME_RE.match(body.username):
        raise HTTPException(422, "아이디는 소문자로 시작, 소문자·숫자·밑줄·점·하이픈 2~32자예요")
    if problem := accounts.password_problem(body.password):
        raise HTTPException(422, problem)
    if await accounts.get(session, body.username):
        raise HTTPException(409, "같은 아이디가 있어요")
    u = ConsoleUser(username=body.username, password_hash=await run_in_threadpool(accounts.hash_password, body.password))
    session.add(u)
    audit.add(session, actor, "user.create", body.username)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise HTTPException(409, "같은 아이디가 있어요") from e
    await session.refresh(u)
    return _out(u, actor)


@router.delete("/{username}", status_code=204)
async def delete_user(username: str, session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)):
    if username == actor:
        raise HTTPException(409, "지금 로그인한 계정은 지울 수 없어요")
    u = await accounts.get(session, username)
    if not u:
        raise HTTPException(404, "계정이 없어요")
    if await session.scalar(select(func.count()).select_from(ConsoleUser)) <= 1:
        raise HTTPException(409, "마지막 계정은 지울 수 없어요")
    await session.delete(u)
    audit.add(session, actor, "user.delete", username)
    await session.commit()


@router.put("/me/password", status_code=204)
async def change_password(body: PasswordChange, response: Response,
                          session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)):
    """내 비밀번호 바꾸기. 다른 곳의 내 세션은 끊기고, 지금 세션은 새 쿠키로 이어진다."""
    u = await accounts.get(session, actor)
    if not u or not await run_in_threadpool(accounts.verify_password, body.current, u.password_hash):
        await audit.record(session, actor, "user.password", actor, ok=False, error="현재 비밀번호 틀림")
        raise HTTPException(403, "현재 비밀번호가 맞지 않아요")
    if problem := accounts.password_problem(body.new):
        raise HTTPException(422, problem)
    if body.new == body.current:
        raise HTTPException(422, "지금과 다른 비밀번호를 쓰세요")
    u.password_hash = await run_in_threadpool(accounts.hash_password, body.new)
    u.password_changed_at = func.now()
    audit.add(session, actor, "user.password", actor)
    await session.commit()
    await session.refresh(u)
    set_session_cookie(response, u)
