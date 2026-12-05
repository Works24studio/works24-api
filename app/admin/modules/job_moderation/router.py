from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.job_moderation.repository import AdminJobModerationRepository
from app.admin.modules.job_moderation.schemas import (
    AdminJobDetailResponse,
    AdminJobListItem,
    AdminJobModerationDecisionRequest,
    AdminJobTelemetryResponse,
    JobAtsPipelineSnapshot,
)
from app.admin.modules.job_moderation.service import AdminJobModerationService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/jobs", tags=["Admin Job Review & Moderation"])


@router.get("/telemetry", response_model=AdminJobTelemetryResponse, status_code=status.HTTP_200_OK)
async def get_job_moderation_telemetry(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminJobModerationRepository.get_telemetry(db)


@router.get("", status_code=status.HTTP_200_OK)
async def list_all_platform_jobs_for_admin(
    status_filter: Literal[
        "PENDING_REVIEW", "PUBLISHED", "DRAFT", "REJECTED", "PAUSED", "CLOSED", "SUSPENDED"
    ] | None = Query(
        default=None, alias="status", description="Filter by job lifecycle status (e.g., PENDING_REVIEW)"
    ),
    hiring_account_type: Literal["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"] | None = Query(default=None),
    company_id: UUID | None = Query(default=None),
    include_ats: bool = Query(default=False, description="Include per-job ATS funnel summary"),
    q: str | None = Query(default=None, description="Search by job title, location, or company name"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    jobs, total = await AdminJobModerationRepository.list_jobs(
        db=db,
        status=status_filter,
        hiring_account_type=hiring_account_type,
        company_id=company_id,
        search=q,
        limit=limit,
        offset=offset,
    )
    items = []
    for j in jobs:
        ats_snap = (
            await AdminJobModerationRepository.get_job_ats_pipeline_snapshot(db, j.id)
            if include_ats
            else None
        )
        items.append(AdminJobModerationService.serialize_list_item(j, ats_summary=ats_snap))

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
    }


@router.get("/{job_id}/ats-summary", response_model=JobAtsPipelineSnapshot, status_code=status.HTTP_200_OK)
async def get_job_ats_summary_for_admin(
    job_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    record = await AdminJobModerationRepository.get_job_with_poster(db, job_id)
    if not record:
        from app.core.exceptions import ResourceNotFoundError

        raise ResourceNotFoundError("We couldn't find that job posting.")
    return await AdminJobModerationRepository.get_job_ats_pipeline_snapshot(db, job_id)


@router.get("/{job_id}", response_model=AdminJobDetailResponse, status_code=status.HTTP_200_OK)
async def get_admin_job_detail(
    job_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminJobModerationService.get_job_detail(db=db, job_id=job_id)


@router.post("/{job_id}/moderate", response_model=AdminJobDetailResponse, status_code=status.HTTP_200_OK)
async def moderate_and_activate_job(
    job_id: UUID,
    payload: AdminJobModerationDecisionRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminJobModerationService.moderate_job(
        db=db, job_id=job_id, admin_user=admin_user, payload=payload
    )