from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.email import send_email
from app.core.redis import cache_delete
from app.shared.models.billing import CompanySubscription
from app.shared.models.company import Company


async def process_expired_trials_and_send_daily_reminders() -> int:
    """
    Marks expired 7-day ₹1 trials as TRIAL_EXPIRED, clears Redis entitlement cache,
    and dispatches automated daily reminder emails until a paid plan is activated.
    """
    now = datetime.now(timezone.utc)
    cutoff_24h = now - timedelta(hours=23)
    sent_count = 0

    async with AsyncSessionLocal() as db:
        stmt = (
            select(CompanySubscription)
            .options(selectinload(CompanySubscription.plan))
            .where(
                CompanySubscription.status.in_(["TRIAL_ACTIVE", "TRIAL_EXPIRED"]),
                CompanySubscription.trial_ends_at <= now,
            )
        )
        expired_subs = (await db.execute(stmt)).scalars().all()

        for sub in expired_subs:
            sub.status = "TRIAL_EXPIRED"
            await cache_delete(f"billing:entitlement:{sub.company_id}")

            if sub.last_reminder_sent_at and sub.last_reminder_sent_at > cutoff_24h:
                continue

            company = (
                await db.execute(select(Company).where(Company.id == sub.company_id))
            ).scalar_one_or_none()
            if not company or not company.work_email:
                continue

            upgrade_url = f"{settings.EMPLOYER_PORTAL_URL}/pricing"
            await send_email(
                to_email=company.work_email,
                subject="Action Required: Your Works24 7-Day Trial Has Ended",
                html_body=(
                    f"<p>Hello {company.representative_name or company.name},</p>"
                    "<p>Your 7-day ₹1 trial on <strong>Works24</strong> (operated by VAM) has ended.</p>"
                    "<p>To continue posting jobs, unlocking candidate resumes, and managing your hiring pipeline, "
                    f"please choose a subscription plan and complete payment here:</p>"
                    f'<p><a href="{upgrade_url}"><strong>Choose a Works24 Plan &amp; Complete Payment</strong></a></p>'
                ),
            )
            sub.last_reminder_sent_at = now
            sub.reminder_count += 1
            sent_count += 1

        await db.commit()
    return sent_count