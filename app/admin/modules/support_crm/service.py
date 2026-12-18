from datetime import datetime, timedelta, timezone
from uuid import UUID
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.support_crm.notifications import (
    build_staff_reply_user_email,
    send_transactional_email_bg,
)
from app.admin.modules.support_crm.repository import AdminSupportRepository
from app.admin.modules.support_crm.schemas import (
    AdminTicketAssignRequest,
    AdminTicketMessageRequest,
    AdminTicketStatusRequest,
)
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.platform.modules.notifications.service import NotificationService
from app.platform.modules.support.constants import SLA_HOURS_BY_PRIORITY
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.support import SupportTicket, SupportTicketMessage
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode
from app.shared.rbac.service import PermissionService


class AdminSupportService:
    @staticmethod
    def serialize_admin_ticket_summary(ticket: SupportTicket) -> dict:
        now = datetime.now(timezone.utc)
        is_sla_breached = bool(
            ticket.sla_due_at
            and ticket.sla_due_at < now
            and ticket.status in ("OPEN", "IN_PROGRESS", "WAITING_ON_USER")
        )
        return {
            "id": ticket.id,
            "ticket_code": ticket.ticket_code,
            "status": ticket.status,
            "priority": ticket.priority,
            "category": ticket.category,
            "subject": ticket.subject,
            "requester": {
                "user_id": ticket.requester_user_id,
                "email": ticket.requester.email if ticket.requester else None,
                "persona": ticket.requester_persona,
                "company_id": ticket.company_id,
                "company_name": ticket.company.name if ticket.company else None,
            },
            "related_resource_type": ticket.related_resource_type,
            "related_resource_id": ticket.related_resource_id,
            "assignee": (
                {"user_id": ticket.assignee.id, "email": ticket.assignee.email}
                if ticket.assignee
                else None
            ),
            "first_response_at": ticket.first_response_at,
            "sla_due_at": ticket.sla_due_at,
            "is_sla_breached": is_sla_breached,
            "resolved_at": ticket.resolved_at,
            "closed_at": ticket.closed_at,
            "csat_rating": ticket.csat_rating,
            "csat_feedback": ticket.csat_feedback,
            "created_at": ticket.created_at,
            "updated_at": ticket.updated_at,
        }

    @staticmethod
    def serialize_admin_ticket_detail(ticket: SupportTicket) -> dict:
        data = AdminSupportService.serialize_admin_ticket_summary(ticket)
        data["messages"] = [
            {
                "message_id": m.id,
                "sender_user_id": m.sender_user_id,
                "sender_type": m.sender_type,
                "is_internal_note": m.is_internal_note,
                "body": m.body,
                "attachments": m.attachments_json or [],
                "created_at": m.created_at,
            }
            for m in (ticket.messages or [])
        ]
        return data

    @staticmethod
    async def assign_or_escalate_ticket(
        db: AsyncSession,
        ticket_id: UUID,
        actor_admin: User,
        payload: AdminTicketAssignRequest,
    ) -> dict:
        ticket = await AdminSupportRepository.get_ticket_full(db, ticket_id)
        if not ticket:
            raise ResourceNotFoundError("Support ticket not found.")

        notes: list[str] = []

        if payload.assigned_to_user_id is not None:
            can_assign_others = await PermissionService.has_permission(
                db=db,
                user_id=actor_admin.id,
                permission_code=PermissionCode.ADMIN_SUPPORT_ASSIGN.value,
                company_id=None,
            )
            if payload.assigned_to_user_id != actor_admin.id and not can_assign_others:
                raise Works24Exception(
                    message="Only Support Leads or Super Admins can assign tickets to other staff members.",
                    status_code=403,
                    code="SUPPORT_ASSIGN_FORBIDDEN",
                )

            target_staff = (
                await db.execute(
                    select(User)
                    .join(UserRoleAssignment, UserRoleAssignment.user_id == User.id)
                    .join(Role, Role.id == UserRoleAssignment.role_id)
                    .where(
                        User.id == payload.assigned_to_user_id,
                        User.account_status == "ACTIVE",
                        UserRoleAssignment.company_id.is_(None),
                        Role.name.in_(["SUPER_ADMIN", "SUPPORT_LEAD", "SUPPORT_AGENT"]),
                    )
                )
            ).scalar_one_or_none()
            if not target_staff:
                raise ResourceNotFoundError("Target staff member not found or inactive.")

            ticket.assigned_to_user_id = target_staff.id
            ticket.assigned_at = datetime.now(timezone.utc)
            if ticket.status == "OPEN":
                ticket.status = "IN_PROGRESS"
            notes.append(f"Assigned to {target_staff.email}")

            if target_staff.id != actor_admin.id:
                await NotificationService.emit(
                    db,
                    user_id=target_staff.id,
                    realm="ADMIN",
                    category="SUPPORT",
                    severity="INFO",
                    title=f"Ticket Assigned: {ticket.ticket_code}",
                    message=f"{ticket.subject} has been assigned to you.",
                    action_url="/admin/support",
                )

        if payload.priority is not None and payload.priority != ticket.priority:
            old_p = ticket.priority
            ticket.priority = payload.priority
            sla_hours = SLA_HOURS_BY_PRIORITY.get(payload.priority, 24)
            ticket.sla_due_at = ticket.created_at + timedelta(hours=sla_hours)
            notes.append(f"Priority changed {old_p} -> {payload.priority}")

        if notes:
            db.add(
                SupportTicketMessage(
                    ticket_id=ticket.id,
                    sender_user_id=actor_admin.id,
                    sender_type="SYSTEM",
                    is_internal_note=True,
                    body=f"[CRM Action by {actor_admin.email}] " + "; ".join(notes),
                )
            )
            await log_audit_event(
                db=db,
                actor_user_id=actor_admin.id,
                action="SUPPORT_TICKET_ASSIGNED_OR_ESCALATED",
                resource_type="SUPPORT_TICKET",
                resource_id=ticket.id,
            )
            await db.commit()

        hydrated = await AdminSupportRepository.get_ticket_full(db, ticket.id)
        return AdminSupportService.serialize_admin_ticket_detail(hydrated)

    @staticmethod
    async def post_staff_message(
        db: AsyncSession,
        ticket_id: UUID,
        actor_admin: User,
        payload: AdminTicketMessageRequest,
        background_tasks: BackgroundTasks,
    ) -> dict:
        ticket = await AdminSupportRepository.get_ticket_full(db, ticket_id)
        if not ticket:
            raise ResourceNotFoundError("Support ticket not found.")

        now = datetime.now(timezone.utc)

        if not ticket.assigned_to_user_id:
            ticket.assigned_to_user_id = actor_admin.id
            ticket.assigned_at = now

        db.add(
            SupportTicketMessage(
                ticket_id=ticket.id,
                sender_user_id=actor_admin.id,
                sender_type="SUPPORT_STAFF",
                is_internal_note=payload.is_internal_note,
                body=payload.message.strip(),
                attachments_json=[a.model_dump() for a in payload.attachments],
            )
        )

        send_email = False
        if not payload.is_internal_note:
            if not ticket.first_response_at:
                ticket.first_response_at = now
            if payload.mark_resolved:
                ticket.status = "RESOLVED"
                ticket.resolved_at = now
            else:
                ticket.status = "WAITING_ON_USER"
            send_email = True

            await NotificationService.emit(
                db,
                user_id=ticket.requester_user_id,
                company_id=ticket.company_id,
                category="SUPPORT",
                severity="SUCCESS" if payload.mark_resolved else "INFO",
                title=(
                    f"Ticket Resolved: {ticket.ticket_code}"
                    if payload.mark_resolved
                    else f"Support Reply on {ticket.ticket_code}"
                ),
                message=f"Works24 Support responded to '{ticket.subject}'.",
                action_url="/platform/support",
            )

        requester_email = ticket.requester.email if ticket.requester else None
        t_code = ticket.ticket_code
        t_subj = ticket.subject

        await log_audit_event(
            db=db,
            actor_user_id=actor_admin.id,
            action="SUPPORT_INTERNAL_NOTE_ADDED" if payload.is_internal_note else "SUPPORT_PUBLIC_REPLY_SENT",
            resource_type="SUPPORT_TICKET",
            resource_id=ticket.id,
        )
        await db.commit()

        if send_email and requester_email:
            subj, html = build_staff_reply_user_email(
                user_email=requester_email,
                ticket_code=t_code,
                subject=t_subj,
                reply_body=payload.message.strip(),
                is_resolved=payload.mark_resolved,
            )
            background_tasks.add_task(send_transactional_email_bg, requester_email, subj, html)

        hydrated = await AdminSupportRepository.get_ticket_full(db, ticket.id)
        return AdminSupportService.serialize_admin_ticket_detail(hydrated)

    @staticmethod
    async def update_ticket_status(
        db: AsyncSession,
        ticket_id: UUID,
        actor_admin: User,
        payload: AdminTicketStatusRequest,
    ) -> dict:
        ticket = await AdminSupportRepository.get_ticket_full(db, ticket_id)
        if not ticket:
            raise ResourceNotFoundError("Support ticket not found.")

        now = datetime.now(timezone.utc)
        old_status = ticket.status
        ticket.status = payload.status
        if payload.status == "RESOLVED" and not ticket.resolved_at:
            ticket.resolved_at = now
        if payload.status == "CLOSED" and not ticket.closed_at:
            ticket.closed_at = now

        if payload.status in ("RESOLVED", "CLOSED"):
            await NotificationService.emit(
                db,
                user_id=ticket.requester_user_id,
                company_id=ticket.company_id,
                category="SUPPORT",
                severity="SUCCESS" if payload.status == "RESOLVED" else "INFO",
                title=f"Ticket {payload.status.title()}: {ticket.ticket_code}",
                message=f"Your support ticket '{ticket.subject}' has been marked as {payload.status.lower()}.",
                action_url="/platform/support",
            )

        db.add(
            SupportTicketMessage(
                ticket_id=ticket.id,
                sender_user_id=actor_admin.id,
                sender_type="SYSTEM",
                is_internal_note=True,
                body=f"[Status {old_status} -> {payload.status} by {actor_admin.email}] {payload.internal_reason or ''}".strip(),
            )
        )
        await log_audit_event(
            db=db,
            actor_user_id=actor_admin.id,
            action=f"SUPPORT_TICKET_SET_{payload.status}",
            resource_type="SUPPORT_TICKET",
            resource_id=ticket.id,
        )
        await db.commit()
        hydrated = await AdminSupportRepository.get_ticket_full(db, ticket.id)
        return AdminSupportService.serialize_admin_ticket_detail(hydrated)