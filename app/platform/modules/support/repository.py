from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.shared.models.support import SupportTicket


class UserSupportRepository:
    @staticmethod
    async def list_user_tickets(
        db: AsyncSession,
        user_id: UUID,
        status: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[SupportTicket], int]:
        filters = [SupportTicket.requester_user_id == user_id]
        if status:
            filters.append(SupportTicket.status == status)

        total = (await db.execute(select(func.count(SupportTicket.id)).where(*filters))).scalar_one()
        stmt = (
            select(SupportTicket)
            .options(selectinload(SupportTicket.assignee), selectinload(SupportTicket.company))
            .where(*filters)
            .order_by(SupportTicket.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await db.execute(stmt)).scalars().all()), total

    @staticmethod
    async def get_user_ticket_by_code(
        db: AsyncSession, ticket_code: str, user_id: UUID
    ) -> SupportTicket | None:
        stmt = (
            select(SupportTicket)
            .options(
                selectinload(SupportTicket.assignee),
                selectinload(SupportTicket.company),
                selectinload(SupportTicket.messages),
            )
            .where(
                SupportTicket.ticket_code == ticket_code.strip().upper(),
                SupportTicket.requester_user_id == user_id,
            )
        )
        return (await db.execute(stmt)).scalar_one_or_none()