from datetime import datetime, timezone
import logging
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.celery_app import celery_app
from app.core.audit import log_audit_event
from app.core.config import settings
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.support import SupportTicket
from app.shared.models.user import User
from app.worker.db_runner import redis_distributed_lock, run_async_task
from app.worker.tasks.email_tasks import deliver_transactional_email

logger = logging.getLogger(__name__)


async def _escalate_sla_coro(db: AsyncSession) -> dict:
    async with redis_distributed_lock("escalate_sla_breached_tickets", ttl_seconds=300) as acquired:
        if not acquired:
            return {"status": "skipped_locked"}

        now = datetime.now(timezone.utc)
        breached = list(
            (
                await db.execute(
                    select(SupportTicket)
                    .where(
                        SupportTicket.sla_due_at.is_not(None),
                        SupportTicket.sla_due_at < now,
                        SupportTicket.status.in_(["OPEN", "IN_PROGRESS", "WAITING_ON_USER"]),
                    )
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        if not breached:
            return {"status": "ok", "newly_escalated": 0}

        lead_emails = list(
            set(
                (
                    await db.execute(
                        select(User.email)
                        .join(UserRoleAssignment, UserRoleAssignment.user_id == User.id)
                        .join(Role, Role.id == UserRoleAssignment.role_id)
                        .where(
                            User.account_status == "ACTIVE",
                            UserRoleAssignment.company_id.is_(None),
                            Role.name.in_(["SUPER_ADMIN", "SUPPORT_LEAD"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
        )

        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        newly_escalated = 0
        try:
            for ticket in breached:
                dedup_key = f"sla_alert_sent:{ticket.id}"
                if await r.exists(dedup_key):
                    continue

                await r.set(dedup_key, "1", ex=86400)  # Alert once per 24h per breached ticket
                newly_escalated += 1

                await log_audit_event(
                    db=db,
                    actor_user_id=None,
                    action="SYSTEM_SUPPORT_SLA_BREACHED",
                    resource_type="SUPPORT_TICKET",
                    resource_id=ticket.id,
                )

                for email in lead_emails:
                    deliver_transactional_email.delay(
                        to_email=email,
                        subject=f"[SLA BREACH] {ticket.ticket_code} ({ticket.priority}): {ticket.subject}",
                        html_body=(
                            f"<p>Support ticket <strong>{ticket.ticket_code}</strong> has breached its SLA target.</p>"
                            f"<p><strong>Priority:</strong> {ticket.priority}<br/>"
                            f"<strong>Status:</strong> {ticket.status}<br/>"
                            f"<strong>Subject:</strong> {ticket.subject}</p>"
                            "<p>Please review and assign in the Works24 Admin CRM Support Queue.</p>"
                        ),
                    )
            await db.commit()
        finally:
            await r.aclose()

        return {"status": "ok", "newly_escalated": newly_escalated}


@celery_app.task(name="app.worker.tasks.support_tasks.escalate_sla_breached_tickets")
def escalate_sla_breached_tickets() -> dict:
    return run_async_task(_escalate_sla_coro)