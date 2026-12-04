from typing import Literal
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.applications.repository import ApplicationRepository
from app.platform.modules.applications.schemas import JobApplyRequest
from app.platform.modules.applications.service import ApplicationService
from app.platform.modules.candidate.repository import CandidateRepository
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/candidate", tags=["Candidate Applications & Tracker"])


@router.post("/jobs/{job_id}/apply", status_code=status.HTTP_201_CREATED)
async def apply_to_job(
    job_id: UUID,
    background_tasks: BackgroundTasks,
    payload: JobApplyRequest = JobApplyRequest(),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_JOB_APPLY)),
    db: AsyncSession = Depends(get_db),
):
    return await ApplicationService.apply_to_job(
        db=db,
        user=current_user,
        job_id=job_id,
        payload=payload,
        background_tasks=background_tasks,
    )


@router.get("/applications", status_code=status.HTTP_200_OK)
async def list_my_applications(
    status_filter: Literal[
        "APPLIED", "VIEWED", "SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED", "REJECTED", "WITHDRAWN"
    ] | None = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_JOB_APPLY)),
    db: AsyncSession = Depends(get_db),
):
    """My Applications Tracker: shows Applied, Viewed, Shortlisted, Interview Scheduled & timeline."""
    profile = await CandidateRepository.get_profile_by_user_id(db, current_user.id)
    if not profile:
        raise ResourceNotFoundError("Candidate profile not found.")
    apps, total = await ApplicationRepository.list_candidate_applications(
        db=db, candidate_profile_id=profile.id, status=status_filter, limit=limit, offset=offset
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [ApplicationService.serialize_candidate_application(a) for a in apps],
    }


@router.get("/applications/{application_id}", status_code=status.HTTP_200_OK)
async def get_my_application_detail(
    application_id: UUID,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_JOB_APPLY)),
    db: AsyncSession = Depends(get_db),
):
    profile = await CandidateRepository.get_profile_by_user_id(db, current_user.id)
    if not profile:
        raise ResourceNotFoundError("Candidate profile not found.")
    app = await ApplicationRepository.get_candidate_application_detail(db, application_id, profile.id)
    if not app:
        raise ResourceNotFoundError("Application not found.")
    return ApplicationService.serialize_candidate_application(app)


@router.post("/applications/{application_id}/withdraw", status_code=status.HTTP_200_OK)
async def withdraw_my_application(
    application_id: UUID,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_JOB_APPLY)),
    db: AsyncSession = Depends(get_db),
):
    return await ApplicationService.withdraw_application(
        db=db, user=current_user, application_id=application_id
    )