from datetime import datetime, timedelta, timezone
import logging
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.celery_app import celery_app
from app.core.config import settings
from app.platform.modules.engagement.repository import EngagementRepository
from app.platform.modules.jobs.matching_engine import score_job_for_candidate
from app.platform.modules.jobs.service import JobService
from app.shared.models.candidate import CandidateProfile
from app.shared.models.engagement import CandidateJobAlert, CandidateVisibilitySetting
from app.shared.models.job import Job
from app.shared.models.user import User
from app.worker.db_runner import redis_distributed_lock, run_async_task
from app.worker.tasks.email_tasks import deliver_transactional_email

logger = logging.getLogger(__name__)


async def _send_ai_digests_coro(db: AsyncSession) -> dict:
    async with redis_distributed_lock("send_daily_candidate_ai_digests", ttl_seconds=1800) as acquired:
        if not acquired:
            return {"status": "skipped_locked"}

        since = datetime.now(timezone.utc) - timedelta(hours=24)
        recent_jobs = list(
            (
                await db.execute(
                    select(Job)
                    .options(selectinload(Job.company), selectinload(Job.client_company))
                    .where(Job.status == "PUBLISHED", Job.published_at >= since)
                    .order_by(Job.published_at.desc())
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        if not recent_jobs:
            return {"status": "ok", "digests_queued": 0, "reason": "no_new_jobs_24h"}

        cand_rows = (
            await db.execute(
                select(CandidateProfile, User, CandidateVisibilitySetting)
                .join(User, User.id == CandidateProfile.user_id)
                .outerjoin(
                    CandidateVisibilitySetting,
                    CandidateVisibilitySetting.candidate_profile_id == CandidateProfile.id,
                )
                .options(selectinload(CandidateProfile.skills))
                .where(
                    User.account_status == "ACTIVE",
                    CandidateProfile.completeness_score >= 40,
                )
                .limit(500)
            )
        ).all()

        now = datetime.now(timezone.utc)
        today_str = now.strftime("%Y-%m-%d")
        is_sunday = now.weekday() == 6
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        digests_queued = 0

        try:
            for profile, user, vis in cand_rows:
                if vis and not vis.daily_ai_digest_enabled:
                    continue

                dedup_key = f"ai_digest_sent:{user.id}:{today_str}"
                if await r.exists(dedup_key):
                    continue

                matched_by_job_id: dict = {}

                # 1. Evaluate Candidate's Custom Job Alerts (DAILY or WEEKLY on Sundays)
                alerts = list(
                    (
                        await db.execute(
                            select(CandidateJobAlert).where(
                                CandidateJobAlert.candidate_profile_id == profile.id,
                                CandidateJobAlert.is_active.is_(True),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for al in alerts:
                    if al.frequency == "PAUSED":
                        continue
                    if al.frequency == "WEEKLY" and not is_sunday:
                        continue
                    window = timedelta(days=7) if al.frequency == "WEEKLY" else timedelta(hours=24)
                    alert_jobs = await EngagementRepository.match_jobs_for_alert(
                        db, al, published_since=now - window, limit=10
                    )
                    for j in alert_jobs:
                        card = JobService.serialize_public_job_card(j)
                        fit = score_job_for_candidate(profile, j)
                        matched_by_job_id[j.id] = (
                            fit["match_score"],
                            j.job_title,
                            card["hiring_organisation_display"],
                            j.job_location,
                            f"Alert: {al.alert_name}",
                        )
                    al.last_sent_at = now

                # 2. Supplement with Top AI Profile Matches (>= 75%)
                for job in recent_jobs:
                    if job.id in matched_by_job_id:
                        continue
                    fit = score_job_for_candidate(profile, job)
                    if fit["match_score"] >= 75:
                        card = JobService.serialize_public_job_card(job)
                        matched_by_job_id[job.id] = (
                            fit["match_score"],
                            job.job_title,
                            card["hiring_organisation_display"],
                            job.job_location,
                            f"{fit['match_score']}% AI Fit",
                        )

                if not matched_by_job_id:
                    continue

                top_5 = sorted(matched_by_job_id.values(), key=lambda x: x[0], reverse=True)[:5]
                items_html = "".join(
                    f"<li><strong>{title}</strong> ({org} — {loc or 'Remote/India'}) — <em>{tag}</em></li>"
                    for _, title, org, loc, tag in top_5
                )
                deliver_transactional_email.delay(
                    to_email=user.email,
                    subject=f"Works24 Job Alert: {len(top_5)} matching roles for you today",
                    html_body=(
                        f"<p>Hi {profile.full_name},</p>"
                        "<p>Here are your top matching opportunities from your Job Alerts and AI Profile Match:</p>"
                        f"<ul>{items_html}</ul>"
                        "<p>Log in to Works24 to view details and apply in one click.</p>"
                    ),
                )
                await r.set(dedup_key, "1", ex=86400)
                digests_queued += 1

            await db.commit()
        finally:
            await r.aclose()

        return {"status": "ok", "digests_queued": digests_queued}


@celery_app.task(name="app.worker.tasks.digest_tasks.send_daily_candidate_ai_digests")
def send_daily_candidate_ai_digests() -> dict:
    return run_async_task(_send_ai_digests_coro)