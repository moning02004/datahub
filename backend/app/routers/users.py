"""콘솔 로그인 계정 관리 (설정 화면): 목록·추가·삭제·역할·이름·비밀번호 (services/accounts.py).

변경은 최고관리자(owner)만 (deps.enforce_role), /users/me/* 는 누구나 자기 것만.
최고관리자가 한 명도 없게 되는 변경(마지막 owner 의 역할 낮추기·삭제)은 막는다.
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..db import get_session
from ..deps import current_actor
from ..models import ConsoleUser
from ..schemas import ConsoleUserCreate, ConsoleUserOut, NameChange, PasswordChange, PasswordReset, RoleChange
from ..services import accounts
from .auth import set_session_cookie

router = APIRouter(prefix="/users", tags=["users"])


def _out(u: ConsoleUser, me: str) -> ConsoleUserOut:
    return ConsoleUserOut(username=u.username, name=u.name, role=u.role, last_login_at=u.last_login_at,
                          created_at=u.created_at, password_changed_at=u.password_changed_at, me=u.username == me)


async def _owners(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(ConsoleUser).where(ConsoleUser.role == "owner")) or 0


async def _target(session: AsyncSession, username: str) -> ConsoleUser:
    u = await accounts.get(session, username)
    if not u:
        raise HTTPException(404, "계정이 없어요")
    return u


@router.get("", response_model=list[ConsoleUserOut])
async def list_users(session: AsyncSession = Depends(get_session), actor: str = Depends(current_actor)):
    return [_out(u, actor) for u in await session.scalars(select(ConsoleUser).order_by(ConsoleUser.id))]


@router.post("", response_model=ConsoleUserOut, status_code=201)
async def add_user(body: ConsoleUserCreate, session: AsyncSession = Depends(get_session),
                   actor: str = Depends(current_actor)):
    if not accounts.USERNAME_RE.match(body.username) or body.username == "me":
        raise HTTPException(422, "아이디는 소문자로 시작, 소문자·숫자·밑줄·점·하이픈 2~32자예요")
    if problem := accounts.password_problem(body.password):
        raise HTTPException(422, problem)
    if await accounts.get(session, body.username):
        raise HTTPException(409, "같은 아이디가 있어요")
    u = ConsoleUser(username=body.username, name=body.name.strip() or None, role=body.role,
                    password_hash=await run_in_threadpool(accounts.hash_password, body.password))
    session.add(u)
    audit.add(session, actor, "user.create", body.username, role=body.role)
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
    u = await _target(session, username)
    if u.role == "owner" and await _owners(session) <= 1:
        raise HTTPException(409, "마지막 최고관리자는 지울 수 없어요")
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


@router.put("/me/name", response_model=ConsoleUserOut)
async def change_my_name(body: NameChange, session: AsyncSession = Depends(get_session),
                         actor: str = Depends(current_actor)):
    u = await _target(session, actor)
    u.name = body.name.strip() or None
    audit.add(session, actor, "user.name", actor)
    await session.commit()
    await session.refresh(u)
    return _out(u, actor)


@router.put("/{username}/role", response_model=ConsoleUserOut)
async def change_role(username: str, body: RoleChange, session: AsyncSession = Depends(get_session),
                      actor: str = Depends(current_actor)):
    u = await _target(session, username)
    if u.role == body.role:
        return _out(u, actor)
    if u.role == "owner" and await _owners(session) <= 1:
        raise HTTPException(409, "마지막 최고관리자의 역할은 바꿀 수 없어요")
    old = u.role
    u.role = body.role
    audit.add(session, actor, "user.role", username, old=old, new=body.role)
    await session.commit()
    await session.refresh(u)
    return _out(u, actor)


@router.put("/{username}/password", status_code=204)
async def reset_password(username: str, body: PasswordReset, session: AsyncSession = Depends(get_session),
                         actor: str = Depends(current_actor)):
    """다른 계정의 비밀번호를 새로 정한다 (최고관리자). 그 계정의 로그인은 모두 끊긴다. 내 것은 /me/password 로."""
    if username == actor:
        raise HTTPException(409, "내 비밀번호는 현재 비밀번호를 확인하고 바꿔요")
    u = await _target(session, username)
    if problem := accounts.password_problem(body.new):
        raise HTTPException(422, problem)
    u.password_hash = await run_in_threadpool(accounts.hash_password, body.new)
    u.password_changed_at = func.now()
    audit.add(session, actor, "user.password", username, reset=True)
    await session.commit()


@router.put("/{username}/name", response_model=ConsoleUserOut)
async def change_name(username: str, body: NameChange, session: AsyncSession = Depends(get_session),
                      actor: str = Depends(current_actor)):
    u = await _target(session, username)
    u.name = body.name.strip() or None
    audit.add(session, actor, "user.name", username)
    await session.commit()
    await session.refresh(u)
    return _out(u, actor)
