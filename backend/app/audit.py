from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditLog


async def record(session: AsyncSession, actor: str, action: str, target: str, ok: bool = True, **detail) -> None:
    session.add(AuditLog(actor=actor, action=action, target=target, ok=ok, detail=detail))
    await session.commit()
