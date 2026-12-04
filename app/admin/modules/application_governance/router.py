from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.application_governance.repository import AdminApplicationGovernanceRepository
from app.admin.modules.application_governance.schemas import (
    AdminApplicationDetailResponse,
    AdminApplicationListItem,
    AdminApplicationOverrideRequest,
    AdminApplicationTelemetryResponse,
)
from app.admin.modules.application_governance.service import AdminApplicationGovernanceService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/applications", tags=["Admin Application & ATS Governance"])


@router.get("/telemetry", response_model=AdminApplicationTelemetryResponse, status_code=status.HTTP_200_OK)
async def get_application_funnel_telemetry(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_JOBS_MODERATE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminApplicationGovernanceRepository.get_telemetry(db)


@router.get("", status_code=status.HTTP_200_OK)
async def list_all_platform_applications(
    status_filter: Literal[
        "APPLIED", "VIEWED", "SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED", "REJECTED", "WITHDRAWN"
    ] | None = Query(default=None, alias="status"),
    company_id: UUID | None = Query(default=None),
    job_id: UUID | None = Query(default=None),
    min_match_score: int | None = Query(default=None, ge=0, le=100),
    q: str | None = Query(default=None, description="Search by candidate name, email, job title, or company"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_JOBS_MODERATE)),
    db: AsyncSession = Depends(get_db),
):
    rows, total = await AdminApplicationGovernanceRepository.list_applications(
        db=db,
        status=status_filter,
        company_id=company_id,
        job_id=job_id,
        min_match_score=min_match_score,
        search=q,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            AdminApplicationGovernanceService.serialize_list_item(app, prof, usr)
            for app, prof, usr in rows
        ],
    }


@router.get("/{application_id}", response_model=AdminApplicationDetailResponse, status_code=status.HTTP_200_OK)
async def get_admin_application_detail(
    application_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_JOBS_MODERATE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminApplicationGovernanceService.get_detail(db=db, application_id=application_id)


@router.post("/{application_id}/override", response_model=AdminApplicationDetailResponse, status_code=status.HTTP_200_OK)
async def override_application_status(
    application_id: UUID,
    payload: AdminApplicationOverrideRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_JOBS_MODERATE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminApplicationGovernanceService.override_application_status(
        db=db,
        application_id=application_id,
        admin_user=admin_user,
        payload=payload,
    )