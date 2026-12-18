from datetime import datetime, timedelta, timezone
import random
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.platform.modules.notifications.service import NotificationService
from app.platform.modules.support.constants import SLA_HOURS_BY_PRIORITY, TICKET_CATEGORIES
from app.platform.modules.support.notifications import (
    build_ticket_created_user_email,
    build_user_replied_staff_email,
    send_transactional_email_bg,
)
from app.platform.modules.support.repository import UserSupportRepository
from app.platform.modules.support.schemas import (
    SupportTicketCloseRequest,
    SupportTicketCreateRequest,
    SupportTicketReplyRequest,
)
from app.shared.models.company import Company, CompanyMember
from app.shared.models.support import SupportTicket, SupportTicketMessage
from app.shared.models.user import User


async def _generate_unique_ticket_code(db: AsyncSession) -> str:
    year = datetime.now(timezone.utc).year
    for _ in range(10):
        code = f"TKT-{year}-{random.randint(100000, 999999)}"
        exists = (
            await db.execute(select(SupportTicket.id).where(SupportTicket.ticket_code == code))
        ).scalar_one_or_none()
        if not exists:
            return code
    return f"TKT-{year}-{random.randint(1000000, 9999999)}"


class UserSupportService:
    @staticmethod
    def serialize_ticket_summary(ticket: SupportTicket) -> dict:
        assignee_label = "Works24 Support Team"
        if ticket.assignee:
            local = ticket.assignee.email.split("@")[0].replace(".", " ").title()
            assignee_label = f"{local} (Support Specialist)"

        return {
            "id": ticket.id,
            "ticket_code": ticket.ticket_code,
            "category": ticket.category,
            "priority": ticket.priority,
            "subject": ticket.subject,
            "status": ticket.status,
            "requester_persona": ticket.requester_persona,
            "company_name": ticket.company.name if ticket.company else None,
            "related_resource_type": ticket.related_resource_type,
            "related_resource_id": ticket.related_resource_id,
            "assigned_specialist": assignee_label,
            "sla_due_at": ticket.sla_due_at,
            "resolved_at": ticket.resolved_at,
            "closed_at": ticket.closed_at,
            "csat_rating": ticket.csat_rating,
            "created_at": ticket.created_at,
            "updated_at": ticket.updated_at,
        }

    @staticmethod
    def serialize_ticket_thread(ticket: SupportTicket) -> dict:
        summary = UserSupportService.serialize_ticket_summary(ticket)
        public_messages = [
            {
                "message_id": m.id,
                "sender_type": m.sender_type,
                "sender_label": "You" if m.sender_type == "USER" else "Works24 Support",
                "body": m.body,
                "attachments": m.attachments_json or [],
                "created_at": m.created_at,
            }
            for m in (ticket.messages or [])
            if not m.is_internal_note
        ]
        summary["messages"] = public_messages
        return summary

    @staticmethod
    async def create_ticket(
        db: AsyncSession,
        user: User,
        payload: SupportTicketCreateRequest,
        background_tasks: BackgroundTasks,
    ) -> dict:
        persona = "CANDIDATE"
        company_id = None

        if payload.company_id:
            membership = (
                await db.execute(
                    select(Company, CompanyMember)
                    .join(CompanyMember, CompanyMember.company_id == Company.id)
                    .where(
                        Company.id == payload.company_id,
                        CompanyMember.user_id == user.id,
                        CompanyMember.membership_status == "ACTIVE",
                    )
                )
            ).first()
            if not membership:
                raise Works24Exception(
                    message="You are not an active member of the selected company workspace.",
                    status_code=403,
                    code="INVALID_COMPANY_CONTEXT",
                )
            comp = membership[0]
            company_id = comp.id
            persona = "AGENCY" if comp.account_type == "RECRUITMENT_AGENCY" else "EMPLOYER"

        ticket_code = await _generate_unique_ticket_code(db)
        sla_hours = SLA_HOURS_BY_PRIORITY.get(payload.priority, 24)
        now = datetime.now(timezone.utc)

        ticket = SupportTicket(
            ticket_code=ticket_code,
            requester_user_id=user.id,
            requester_persona=persona,
            company_id=company_id,
            category=payload.category,
            priority=payload.priority,
            related_resource_type=payload.related_resource_type,
            related_resource_id=payload.related_resource_id,
            subject=payload.subject.strip(),
            status="OPEN",
            sla_due_at=now + timedelta(hours=sla_hours),
        )
        db.add(ticket)
        await db.flush()

        db.add(
            SupportTicketMessage(
                ticket_id=ticket.id,
                sender_user_id=user.id,
                sender_type="USER",
                is_internal_note=False,
                body=payload.message.strip(),
                attachments_json=[a.model_dump() for a in payload.attachments],
            )
        )

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="SUPPORT_TICKET_CREATED",
            resource_type="SUPPORT_TICKET",
            resource_id=ticket.id,
        )
        user_email = user.email
        await db.commit()

        subj, html = build_ticket_created_user_email(
            user_email=user_email,
            ticket_code=ticket_code,
            subject=payload.subject.strip(),
            category=payload.category,
            sla_hours=sla_hours,
        )
        background_tasks.add_task(send_transactional_email_bg, user_email, subj, html)

        hydrated = await UserSupportRepository.get_user_ticket_by_code(db, ticket_code, user.id)
        return {
            "message": f"Support ticket {ticket_code} created. Our team will respond shortly.",
            "ticket": UserSupportService.serialize_ticket_thread(hydrated),
        }

    @staticmethod
    async def reply_to_ticket(
        db: AsyncSession,
        user: User,
        ticket_code: str,
        payload: SupportTicketReplyRequest,
        background_tasks: BackgroundTasks,
    ) -> dict:
        ticket = await UserSupportRepository.get_user_ticket_by_code(db, ticket_code, user.id)
        if not ticket:
            raise ResourceNotFoundError("Support ticket not found.")

        if ticket.status == "CLOSED":
            raise Works24Exception(
                message="This ticket is closed. Please reopen it first or create a new ticket.",
                status_code=400,
                code="TICKET_CLOSED",
            )

        db.add(
            SupportTicketMessage(
                ticket_id=ticket.id,
                sender_user_id=user.id,
                sender_type="USER",
                is_internal_note=False,
                body=payload.message.strip(),
                attachments_json=[a.model_dump() for a in payload.attachments],
            )
        )

        if ticket.status in ("WAITING_ON_USER", "RESOLVED"):
            ticket.status = "IN_PROGRESS"
            ticket.resolved_at = None

        if ticket.assigned_to_user_id:
            await NotificationService.emit(
                db,
                user_id=ticket.assigned_to_user_id,
                realm="ADMIN",
                category="SUPPORT",
                severity="INFO",
                title=f"User Replied on {ticket.ticket_code}",
                message=f"{user.email} replied to '{ticket.subject}'.",
                action_url="/admin/support",
            )

        assignee_email = ticket.assignee.email if ticket.assignee else None
        t_code = ticket.ticket_code
        t_subj = ticket.subject
        u_email = user.email

        await db.commit()

        if assignee_email:
            subj, html = build_user_replied_staff_email(
                ticket_code=t_code,
                subject=t_subj,
                requester_email=u_email,
                reply_preview=payload.message.strip(),
            )
            background_tasks.add_task(send_transactional_email_bg, assignee_email, subj, html)

        hydrated = await UserSupportRepository.get_user_ticket_by_code(db, t_code, user.id)
        return UserSupportService.serialize_ticket_thread(hydrated)

    @staticmethod
    async def reopen_ticket(db: AsyncSession, user: User, ticket_code: str) -> dict:
        ticket = await UserSupportRepository.get_user_ticket_by_code(db, ticket_code, user.id)
        if not ticket:
            raise ResourceNotFoundError("Support ticket not found.")
        if ticket.status not in ("RESOLVED", "CLOSED"):
            raise Works24Exception(
                message="Only resolved or closed tickets can be reopened.",
                status_code=400,
                code="INVALID_REOPEN_STATE",
            )
        ticket.status = "OPEN"
        ticket.resolved_at = None
        ticket.closed_at = None
        db.add(
            SupportTicketMessage(
                ticket_id=ticket.id,
                sender_user_id=user.id,
                sender_type="SYSTEM",
                is_internal_note=False,
                body="Ticket reopened by requester.",
            )
        )
        await db.commit()
        hydrated = await UserSupportRepository.get_user_ticket_by_code(db, ticket.ticket_code, user.id)
        return UserSupportService.serialize_ticket_thread(hydrated)

    @staticmethod
    async def close_ticket_with_csat(
        db: AsyncSession,
        user: User,
        ticket_code: str,
        payload: SupportTicketCloseRequest,
    ) -> dict:
        ticket = await UserSupportRepository.get_user_ticket_by_code(db, ticket_code, user.id)
        if not ticket:
            raise ResourceNotFoundError("Support ticket not found.")

        ticket.status = "CLOSED"
        ticket.closed_at = datetime.now(timezone.utc)
        if payload.csat_rating is not None:
            ticket.csat_rating = payload.csat_rating
        if payload.csat_feedback:
            ticket.csat_feedback = payload.csat_feedback.strip()

        db.add(
            SupportTicketMessage(
                ticket_id=ticket.id,
                sender_user_id=user.id,
                sender_type="SYSTEM",
                is_internal_note=False,
                body="Ticket marked as Closed by requester.",
            )
        )
        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="SUPPORT_TICKET_CLOSED_BY_USER",
            resource_type="SUPPORT_TICKET",
            resource_id=ticket.id,
        )
        await db.commit()
        hydrated = await UserSupportRepository.get_user_ticket_by_code(db, ticket.ticket_code, user.id)
        return UserSupportService.serialize_ticket_thread(hydrated)