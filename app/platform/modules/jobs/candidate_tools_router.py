from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.jobs.schemas import JobAlertPreferenceRequest
from app.platform.modules.jobs.service import JobService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/candidate", tags=["Candidate AI Job Tools & Alerts"])


@router.get("/jobs/ai-match", status_code=status.HTTP_200_OK)
async def get_ai_matched_jobs(
    limit: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    """
    AI Match Jobs button: returns ranked live roles with plain-English explanations
    (e.g., 'Matches 4 of 5 required skills. Hybrid role in your preferred location.').
    """
    return await JobService.get_ai_matched_jobs_for_candidate(db=db, user=current_user, limit=limit)


@router.get("/job-alerts", status_code=status.HTTP_200_OK)
async def get_matched_job_alert_preferences(
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.get_or_update_job_alerts(db=db, user=current_user)


@router.put("/job-alerts", status_code=status.HTTP_200_OK)
async def update_matched_job_alert_preferences(
    payload: JobAlertPreferenceRequest,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.get_or_update_job_alerts(db=db, user=current_user, payload=payload)