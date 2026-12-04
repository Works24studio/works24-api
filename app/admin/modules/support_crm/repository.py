from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.support import SupportTicket
from app.shared.models.user import User


class AdminSupportRepository:
    @staticmethod
    async def get_team_dashboard_metrics(db: AsyncSession) -> dict:
        now = datetime.now(timezone.utc)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        status_rows = (
            await db.execute(select(SupportTicket.status, func.count(SupportTicket.id)).group_by(SupportTicket.status))
        ).all()
        counts = {st: cnt for st, cnt in status_rows}

        unassigned_count = (
            await db.execute(
                select(func.count(SupportTicket.id)).where(
                    SupportTicket.assigned_to_user_id.is_(None),
                    SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]),
                )
            )
        ).scalar_one()

        sla_breached_count = (
            await db.execute(
                select(func.count(SupportTicket.id)).where(
                    SupportTicket.sla_due_at.is_not(None),
                    SupportTicket.sla_due_at < now,
                    SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]),
                )
            )
        ).scalar_one()

        resolved_today_count = (
            await db.execute(
                select(func.count(SupportTicket.id)).where(
                    SupportTicket.resolved_at.is_not(None),
                    SupportTicket.resolved_at >= today_start,
                )
            )
        ).scalar_one()

        avg_csat = (
            await db.execute(
                select(func.avg(SupportTicket.csat_rating)).where(SupportTicket.csat_rating.is_not(None))
            )
        ).scalar_one()

        # Staff Workload Breakdown across SUPER_ADMIN, SUPPORT_LEAD, SUPPORT_AGENT
        staff_stmt = (
            select(User.id, User.email, User.account_status, Role.name)
            .join(UserRoleAssignment, UserRoleAssignment.user_id == User.id)
            .join(Role, Role.id == UserRoleAssignment.role_id)
            .where(
                UserRoleAssignment.company_id.is_(None),
                Role.name.in_(["SUPER_ADMIN", "SUPPORT_LEAD", "SUPPORT_AGENT"]),
            )
        )
        staff_rows = (await db.execute(staff_stmt)).all()

        workload_stmt = select(
            SupportTicket.assigned_to_user_id,
            func.sum(
                case((SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]), 1), else_=0)
            ).label("active_cnt"),
            func.sum(
                case((SupportTicket.status.in_(["RESOLVED", "CLOSED"]), 1), else_=0)
            ).label("resolved_cnt"),
            func.sum(
                case(
                    (
                        and_(
                            SupportTicket.sla_due_at.is_not(None),
                            SupportTicket.sla_due_at < now,
                            SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("breached_cnt"),
        ).where(SupportTicket.assigned_to_user_id.is_not(None)).group_by(SupportTicket.assigned_to_user_id)

        workload_map = {
            row.assigned_to_user_id: {
                "active_tickets": int(row.active_cnt or 0),
                "resolved_tickets": int(row.resolved_cnt or 0),
                "sla_breached_tickets": int(row.breached_cnt or 0),
            }
            for row in (await db.execute(workload_stmt)).all()
        }

        staff_map: dict[UUID, dict] = {}
        for uid, email, acc_status, role_name in staff_rows:
            if uid not in staff_map:
                wl = workload_map.get(uid, {"active_tickets": 0, "resolved_tickets": 0, "sla_breached_tickets": 0})
                staff_map[uid] = {
                    "staff_user_id": uid,
                    "email": email,
                    "account_status": acc_status,
                    "roles": [],
                    **wl,
                }
            if role_name not in staff_map[uid]["roles"]:
                staff_map[uid]["roles"].append(role_name)

        return {
            "kpis": {
                "open_count": counts.get("OPEN", 0),
                "in_progress_count": counts.get("IN_PROGRESS", 0),
                "waiting_on_user_count": counts.get("WAITING_ON_USER", 0),
                "unassigned_count": unassigned_count,
                "sla_breached_count": sla_breached_count,
                "resolved_today_count": resolved_today_count,
                "closed_total_count": counts.get("CLOSED", 0),
                "average_csat": round(float(avg_csat), 2) if avg_csat is not None else None,
            },
            "team_workload": list(staff_map.values()),
        }

    @staticmethod
    async def list_tickets(
        db: AsyncSession,
        current_admin_id: UUID,
        queue_view: str = "all",
        status: str | None = None,
        priority: str | None = None,
        category: str | None = None,
        assigned_to_user_id: UUID | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[SupportTicket], int]:
        now = datetime.now(timezone.utc)
        filters = []

        if queue_view == "my_queue":
            filters.append(SupportTicket.assigned_to_user_id == current_admin_id)
        elif queue_view == "unassigned":
            filters.append(SupportTicket.assigned_to_user_id.is_(None))
            filters.append(SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]))
        elif queue_view == "sla_breached":
            filters.append(SupportTicket.sla_due_at.is_not(None))
            filters.append(SupportTicket.sla_due_at < now)
            filters.append(SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]))

        if status:
            filters.append(SupportTicket.status == status)
        if priority:
            filters.append(SupportTicket.priority == priority)
        if category:
            filters.append(SupportTicket.category == category)
        if assigned_to_user_id:
            filters.append(SupportTicket.assigned_to_user_id == assigned_to_user_id)
        if search:
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    SupportTicket.ticket_code.ilike(term),
                    SupportTicket.subject.ilike(term),
                    User.email.ilike(term),
                )
            )

        count_stmt = (
            select(func.count(SupportTicket.id))
            .join(User, User.id == SupportTicket.requester_user_id)
            .where(*filters)
        )
        total = (await db.execute(count_stmt)).scalar_one()

        stmt = (
            select(SupportTicket)
            .join(User, User.id == SupportTicket.requester_user_id)
            .options(
                selectinload(SupportTicket.requester),
                selectinload(SupportTicket.assignee),
                selectinload(SupportTicket.company),
            )
            .where(*filters)
            .order_by(SupportTicket.sla_due_at.asc().nullslast(), SupportTicket.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await db.execute(stmt)).scalars().all()), total

    @staticmethod
    async def get_ticket_full(db: AsyncSession, ticket_id: UUID) -> SupportTicket | None:
        stmt = (
            select(SupportTicket)
            .options(
                selectinload(SupportTicket.requester),
                selectinload(SupportTicket.assignee),
                selectinload(SupportTicket.company),
                selectinload(SupportTicket.messages),
            )
            .where(SupportTicket.id == ticket_id)
        )
        return (await db.execute(stmt)).scalar_one_or_none()