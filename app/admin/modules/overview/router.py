from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.application import JobApplication
from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile
from app.shared.models.company import Company
from app.shared.models.job import Job
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(tags=["Admin Business Overview"])


@router.get("/overview", status_code=status.HTTP_200_OK)
async def get_business_overview(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    since_24h = datetime.now(timezone.utc) - timedelta(hours=24)

    total_candidates = (
        await db.execute(select(func.count(CandidateProfile.id)))
    ).scalar_one()

    total_employers = (
        await db.execute(
            select(func.count(Company.id)).where(
                Company.account_type == "DIRECT_EMPLOYER"
            )
        )
    ).scalar_one()

    total_consultancies = (
        await db.execute(
            select(func.count(Company.id)).where(
                Company.account_type == "RECRUITMENT_AGENCY"
            )
        )
    ).scalar_one()

    active_jobs = (
        await db.execute(
            select(func.count(Job.id)).where(Job.status == "PUBLISHED")
        )
    ).scalar_one()

    total_applications = (
        await db.execute(select(func.count(JobApplication.id)))
    ).scalar_one()

    successful_hiring = (
        await db.execute(
            select(func.count(JobApplication.id)).where(
                JobApplication.status == "HIRED"
            )
        )
    ).scalar_one()

    resume_downloads = (
        await db.execute(
            select(func.count(JobApplication.id)).where(
                JobApplication.viewed_at.is_not(None),
                JobApplication.cv_filename_snapshot.is_not(None),
            )
        )
    ).scalar_one()

    ai_matches = (
        await db.execute(
            select(func.count(JobApplication.id)).where(
                JobApplication.ai_match_score > 0
            )
        )
    ).scalar_one()

    pending_jobs = (
        await db.execute(
            select(func.count(Job.id)).where(Job.status == "PENDING_REVIEW")
        )
    ).scalar_one()

    pending_companies = (
        await db.execute(
            select(func.count(Company.id)).where(
                Company.verification_status == "PENDING"
            )
        )
    ).scalar_one()

    active_users_today = (
        await db.execute(
            select(func.count(func.distinct(AuditLog.actor_user_id))).where(
                AuditLog.created_at >= since_24h,
                AuditLog.actor_user_id.is_not(None),
            )
        )
    ).scalar_one()

    return {
        "total_candidates": total_candidates,
        "total_employers": total_employers,
        "total_consultancies": total_consultancies,
        "active_jobs": active_jobs,
        "total_applications": total_applications,
        "successful_hiring": successful_hiring,
        "paid_subscribers": 0,
        "monthly_revenue_inr": 0,
        "resume_downloads": resume_downloads,
        "ai_matches": ai_matches,
        "pending_approvals": pending_jobs + pending_companies,
        "active_users_today": active_users_today,
    }