from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..models import AuditLog
from ..schemas import AuditOut

router = APIRouter()


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(limit: int = 50, session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(AuditLog).order_by(AuditLog.at.desc()).limit(min(limit, 500)))
    return [AuditOut.model_validate(r, from_attributes=True) for r in rows]
