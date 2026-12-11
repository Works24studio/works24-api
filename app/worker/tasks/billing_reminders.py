import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.celery_app import celery_app
from app.core.config import settings
from app.core.email import send_email
from app.core.redis import cache_delete
from app.shared.models.billing import CompanySubscription
from app.shared.models.company import Company
from app.worker.db_runner import redis_distributed_lock, run_async_task

logger = logging.getLogger(__name__)


async def _process_expired_billing_coro(db: AsyncSession) -> dict:
    """
    Transitions overdue trials to TRIAL_EXPIRED and overdue paid plans to EXPIRED,
    clears Redis entitlement cache, and dispatches at most one reminder email per 24h.
    """
    async with redis_distributed_lock("process_expired_billing_reminders", ttl_seconds=600) as acquired:
        if not acquired:
            return {"status": "skipped_locked"}

        now = datetime.now(timezone.utc)
        cutoff_24h = now - timedelta(hours=23)
        expired_trials_updated = 0
        expired_paid_updated = 0
        emails_sent = 0
        cleared_company_ids: set = set()

        # 1. Expire overdue paid subscriptions
        overdue_paid = (
            await db.execute(
                select(CompanySubscription).where(
                    CompanySubscription.is_trial.is_(False),
                    CompanySubscription.status == "ACTIVE",
                    CompanySubscription.current_period_end <= now,
                )
            )
        ).scalars().all()

        for sub in overdue_paid:
            sub.status = "EXPIRED"
            expired_paid_updated += 1
            cleared_company_ids.add(sub.company_id)

        # 2. Expire overdue 7-day ₹1 trials & send daily reminder emails
        overdue_trials = (
            await db.execute(
                select(CompanySubscription)
                .options(selectinload(CompanySubscription.plan))
                .where(
                    CompanySubscription.is_trial.is_(True),
                    CompanySubscription.status.in_(["TRIAL_ACTIVE", "TRIAL_EXPIRED"]),
                    CompanySubscription.trial_ends_at <= now,
                )
            )
        ).scalars().all()

        upgrade_url = f"{settings.EMPLOYER_PORTAL_URL.rstrip('/')}/pricing"

        for sub in overdue_trials:
            if sub.status != "TRIAL_EXPIRED":
                sub.status = "TRIAL_EXPIRED"
                expired_trials_updated += 1
            cleared_company_ids.add(sub.company_id)

            if sub.last_reminder_sent_at and sub.last_reminder_sent_at > cutoff_24h:
                continue

            company = (
                await db.execute(select(Company).where(Company.id == sub.company_id))
            ).scalar_one_or_none()
            if not company or not company.work_email:
                continue

            try:
                await send_email(
                    to_email=company.work_email,
                    subject="Action Required: Your Works24 7-Day Trial Has Ended",
                    html_body=(
                        f"<p>Hello {company.representative_name or company.name},</p>"
                        "<p>Your 7-day ₹1 trial on <strong>Works24</strong> (operated by VAM) has ended.</p>"
                        "<p>To continue posting jobs, unlocking candidate resumes, and managing your hiring pipeline, "
                        "please choose a subscription plan and complete payment here:</p>"
                        f'<p><a href="{upgrade_url}"><strong>Choose a Works24 Plan &amp; Complete Payment</strong></a></p>'
                    ),
                )
                sub.last_reminder_sent_at = now
                sub.reminder_count += 1
                emails_sent += 1
            except Exception as exc:
                logger.warning("Trial expiry reminder email failed for company %s: %s", sub.company_id, exc)

        await db.commit()

        for cid in cleared_company_ids:
            await cache_delete(f"billing:entitlement:{cid}")

        return {
            "status": "ok",
            "expired_trials_updated": expired_trials_updated,
            "expired_paid_updated": expired_paid_updated,
            "emails_sent": emails_sent,
        }


@celery_app.task(name="app.worker.tasks.billing_reminders.process_expired_trials_and_send_daily_reminders")
def process_expired_trials_and_send_daily_reminders() -> dict:
    return run_async_task(_process_expired_billing_coro)