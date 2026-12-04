from typing import Literal
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.applications.repository import ApplicationRepository
from app.platform.modules.applications.schemas import AtsStageTransitionRequest
from app.platform.modules.applications.service import ApplicationService
from app.platform.modules.jobs.repository import JobRepository
from app.shared.guards.platform_guard import CompanyScopedPrincipal, require_company_permission
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/employer", tags=["Employer & Agency ATS Pipeline"])


@router.get("/jobs/{job_id}/applications", status_code=status.HTTP_200_OK)
async def list_job_applicants_ranked(
    job_id: UUID,
    status_filter: Literal[
        "APPLIED", "VIEWED", "SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED", "REJECTED", "WITHDRAWN"
    ] | None = Query(default=None, alias="status"),
    sort_by: Literal["ai_match_score", "applied_at"] = Query(default="ai_match_score"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.APPLICATION_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
    """Lists incoming applicants ranked by AI Fit Score (0-100%) or application date."""
    job = await JobRepository.get_employer_job(db, job_id, principal.company_id)
    if not job:
        raise ResourceNotFoundError("Job posting not found for your company.")

    rows, total = await ApplicationRepository.list_job_applicants_for_employer(
        db=db,
        job_id=job.id,
        company_id=principal.company_id,
        status=status_filter,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    return {
        "job_id": job.id,
        "job_title": job.job_title,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [ApplicationService.serialize_ats_applicant(app, prof, usr) for app, prof, usr in rows],
    }


@router.get("/applications/{application_id}", status_code=status.HTTP_200_OK)
async def review_applicant_detail(
    application_id: UUID,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.APPLICATION_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
    """Opens full candidate profile + signed CV link; auto-marks APPLIED -> VIEWED on first view."""
    return await ApplicationService.open_applicant_in_ats(
        db=db,
        company_id=principal.company_id,
        application_id=application_id,
        actor_user=principal.user,
    )


@router.patch("/applications/{application_id}/stage", status_code=status.HTTP_200_OK)
async def update_applicant_pipeline_stage(
    application_id: UUID,
    payload: AtsStageTransitionRequest,
    background_tasks: BackgroundTasks,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.APPLICATION_STATUS_UPDATE)),
    db: AsyncSession = Depends(get_db),
):
    """
    Moves candidate through SHORTLISTED, INTERVIEW_SCHEDULED, OFFERED, HIRED, or REJECTED
    and dispatches real-time Resend email notifications to the candidate.
    """
    return await ApplicationService.transition_ats_stage(
        db=db,
        company_id=principal.company_id,
        application_id=application_id,
        actor_user=principal.user,
        payload=payload,
        background_tasks=background_tasks,
    )