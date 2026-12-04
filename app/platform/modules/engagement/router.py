from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.engagement.schemas import (
    CandidateVisibilityUpdateRequest,
    JobAlertCreateRequest,
    JobAlertUpdateRequest,
    SaveJobRequest,
)
from app.platform.modules.engagement.service import EngagementService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(tags=["Candidate Discovery, Saved Jobs, Alerts & Visibility"])


# --- 1. Saved Jobs (Bookmarks) ---
@router.post("/candidate/saved-jobs/{job_id}", status_code=status.HTTP_201_CREATED)
async def save_job_bookmark(
    job_id: UUID,
    payload: SaveJobRequest = SaveJobRequest(),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.save_job(db=db, user=current_user, job_id=job_id, payload=payload)


@router.get("/candidate/saved-jobs", status_code=status.HTTP_200_OK)
async def list_saved_jobs(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.list_saved_jobs_enriched(db=db, user=current_user, limit=limit, offset=offset)


@router.delete("/candidate/saved-jobs/{job_id}", status_code=status.HTTP_200_OK)
async def remove_saved_job(
    job_id: UUID,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.unsave_job(db=db, user=current_user, job_id=job_id)


# --- 2. Naukri-Style Custom Job Alerts ---
@router.post("/candidate/job-alerts", status_code=status.HTTP_201_CREATED)
async def create_custom_job_alert(
    payload: JobAlertCreateRequest,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.create_job_alert(db=db, user=current_user, payload=payload)


@router.get("/candidate/job-alerts", status_code=status.HTTP_200_OK)
async def list_my_job_alerts(
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    items = await EngagementService.list_my_alerts(db=db, user=current_user)
    return {"total": len(items), "items": items}


@router.get("/candidate/job-alerts/{alert_id}/preview", status_code=status.HTTP_200_OK)
async def preview_matching_jobs_for_alert(
    alert_id: UUID,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    """Instant Naukri-style 'See Matching Jobs Now' feed for a configured alert."""
    return await EngagementService.preview_alert_jobs(db=db, user=current_user, alert_id=alert_id)


@router.patch("/candidate/job-alerts/{alert_id}", status_code=status.HTTP_200_OK)
async def update_custom_job_alert(
    alert_id: UUID,
    payload: JobAlertUpdateRequest,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.update_job_alert(db=db, user=current_user, alert_id=alert_id, payload=payload)


@router.delete("/candidate/job-alerts/{alert_id}", status_code=status.HTTP_200_OK)
async def delete_custom_job_alert(
    alert_id: UUID,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.delete_job_alert(db=db, user=current_user, alert_id=alert_id)


# --- 3. Naukri Profile Visibility & Employer Blocklist ---
@router.get("/candidate/visibility", status_code=status.HTTP_200_OK)
async def get_candidate_visibility_settings(
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.get_visibility_settings(db=db, user=current_user)


@router.put("/candidate/visibility", status_code=status.HTTP_200_OK)
async def update_candidate_visibility_settings(
    payload: CandidateVisibilityUpdateRequest,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_WRITE)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.update_visibility_settings(db=db, user=current_user, payload=payload)


# --- 4. Career Home Engagement Telemetry & Public Similar Jobs ---
@router.get("/candidate/engagement/summary", status_code=status.HTTP_200_OK)
async def get_candidate_career_home_summary(
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await EngagementService.get_candidate_engagement_summary(db=db, user=current_user)


@router.get("/public/jobs/{job_id}/similar", status_code=status.HTTP_200_OK)
async def get_similar_jobs(
    job_id: UUID,
    limit: int = Query(default=6, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
):
    items = await EngagementService.get_similar_public_jobs(db=db, job_id=job_id, limit=limit)
    return {"job_id": job_id, "items": items}