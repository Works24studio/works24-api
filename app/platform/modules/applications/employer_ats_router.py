from typing import Literal
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.applications.repository import ApplicationRepository
from app.platform.modules.applications.schemas import AtsStageTransitionRequest
from app.platform.modules.applications.service import ApplicationService
from app.platform.modules.billing.service import PlatformBillingService
from app.platform.modules.jobs.repository import JobRepository
from app.shared.guards.platform_guard import CompanyScopedPrincipal, require_company_permission
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/employer", tags=["Employer & Agency ATS Pipeline"])


@router.get("/applications", status_code=status.HTTP_200_OK)
async def list_company_applicants_talent_database(
    job_id: UUID | None = Query(default=None),
    status_filter: Literal[
        "APPLIED", "VIEWED", "SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED", "REJECTED", "WITHDRAWN"
    ] | None = Query(default=None, alias="status"),
    experience_mode: Literal["FRESHER", "EXPERIENCED"] | None = Query(default=None),
    city: str | None = Query(default=None),
    min_match_score: int | None = Query(default=None, ge=0, le=100),
    q: str | None = Query(default=None, description="Search candidate name, email, headline, skill, or job title"),
    sort_by: Literal["ai_match_score", "applied_at"] = Query(default="ai_match_score"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.APPLICATION_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
    """Cross-job Talent & Applicants Database for Recruiters with entitlement-aware PII masking."""
    billing_status = await PlatformBillingService.get_company_billing_status(
        db=db, company_id=principal.company_id
    )
    mask_pii = billing_status.is_locked or billing_status.entitlement_state == "NO_PLAN"

    rows, total, stage_counts = await ApplicationRepository.list_company_applicants_talent_pool(
        db=db,
        company_id=principal.company_id,
        job_id=job_id,
        status=status_filter,
        experience_mode=experience_mode,
        city=city,
        min_match_score=min_match_score,
        q=q,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    items = []
    for app, prof, usr, job in rows:
        serialized = ApplicationService.serialize_ats_applicant(
            app,
            prof,
            usr,
            include_full_profile=not mask_pii,
            mask_contact_and_cv=mask_pii,
        )
        serialized["job_title"] = job.job_title
        serialized["department"] = job.department
        serialized["job_location"] = job.job_location
        items.append(serialized)

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "contact_locked": mask_pii,
        "stage_counts": stage_counts,
        "items": items,
    }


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
    job = await JobRepository.get_employer_job(db, job_id, principal.company_id)
    if not job:
        raise ResourceNotFoundError("We couldn't find that job posting in your company workspace.")

    billing_status = await PlatformBillingService.get_company_billing_status(
        db=db, company_id=principal.company_id
    )
    mask_pii = billing_status.is_locked or billing_status.entitlement_state == "NO_PLAN"

    rows, total = await ApplicationRepository.list_job_applicants_for_employer(
        db=db,
        job_id=job.id,
        company_id=principal.company_id,
        status=status_filter,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
        include_full_profile=not mask_pii,
    )
    return {
        "job_id": job.id,
        "job_title": job.job_title,
        "total": total,
        "limit": limit,
        "offset": offset,
        "contact_locked": mask_pii,
        "items": [
            ApplicationService.serialize_ats_applicant(
                app,
                prof,
                usr,
                include_full_profile=not mask_pii,
                mask_contact_and_cv=mask_pii,
            )
            for app, prof, usr in rows
        ],
    }


@router.get("/applications/{application_id}", status_code=status.HTTP_200_OK)
async def review_applicant_detail(
    application_id: UUID,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.APPLICATION_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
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
    return await ApplicationService.transition_ats_stage(
        db=db,
        company_id=principal.company_id,
        application_id=application_id,
        actor_user=principal.user,
        payload=payload,
        background_tasks=background_tasks,
    )