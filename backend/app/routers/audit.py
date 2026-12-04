from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..models import AuditLog
from ..schemas import AuditOut

router = APIRouter()


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    action: str | None = Query(None, description="접두어 (예: app, key, db.restore)"),
    q: str | None = Query(None, description="대상·사용자 부분 검색"),
    failed: bool = False,
    session: AsyncSession = Depends(get_session),
):
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if q:
        stmt = stmt.where(or_(AuditLog.target.contains(q, autoescape=True), AuditLog.actor.contains(q, autoescape=True)))
    if failed:
        stmt = stmt.where(AuditLog.ok.is_(False))
    rows = await session.scalars(stmt.order_by(AuditLog.at.desc(), AuditLog.id.desc()).offset(offset).limit(limit))
    return [AuditOut.model_validate(r, from_attributes=True) for r in rows]
