from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.jobs.repository import JobRepository
from app.platform.modules.jobs.schemas import (
    ClientCompanyCreateRequest,
    JobDraftRequest,
    JobLifecycleStatusRequest,
    JobPublishRequest,
)
from app.platform.modules.jobs.service import JobService
from app.shared.guards.platform_guard import CompanyScopedPrincipal, require_company_permission
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/employer", tags=["Employer & Agency Job Posting"])


@router.get("/jobs/form-options", status_code=status.HTTP_200_OK)
async def get_job_posting_form_options():
    return JobService.get_form_options()


@router.get("/client-companies", status_code=status.HTTP_200_OK)
async def list_agency_client_companies(
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_CLIENTS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    clients = await JobRepository.list_agency_clients(db, principal.company_id)
    return {
        "items": [
            {
                "id": c.id,
                "client_name": c.client_name,
                "client_industry": c.client_industry,
                "client_city": c.client_city,
                "client_website": c.client_website,
            }
            for c in clients
        ]
    }


@router.post("/client-companies", status_code=status.HTTP_201_CREATED)
async def add_agency_client_company(
    payload: ClientCompanyCreateRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_CLIENTS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.add_agency_client_company(
        db=db, company_id=principal.company_id, user=principal.user, payload=payload
    )


@router.post("/jobs/preview", status_code=status.HTTP_200_OK)
async def preview_job_listing(
    payload: JobPublishRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_CREATE)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.preview_job_listing(
        db=db, company_id=principal.company_id, payload=payload
    )


@router.post("/jobs/draft", status_code=status.HTTP_201_CREATED)
async def create_job_draft(
    payload: JobDraftRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_CREATE)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.save_job_draft(
        db=db, company_id=principal.company_id, user=principal.user, payload=payload
    )


@router.put("/jobs/{job_id}/draft", status_code=status.HTTP_200_OK)
async def update_job_draft(
    job_id: UUID,
    payload: JobDraftRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_EDIT)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.save_job_draft(
        db=db, company_id=principal.company_id, user=principal.user, payload=payload, job_id=job_id
    )


@router.post("/jobs/publish", status_code=status.HTTP_201_CREATED)
async def publish_new_job(
    payload: JobPublishRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_PUBLISH)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.publish_job(
        db=db, company_id=principal.company_id, user=principal.user, payload=payload
    )


@router.put("/jobs/{job_id}/publish", status_code=status.HTTP_200_OK)
async def publish_existing_job(
    job_id: UUID,
    payload: JobPublishRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_PUBLISH)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.publish_job(
        db=db, company_id=principal.company_id, user=principal.user, payload=payload, job_id=job_id
    )


@router.get("/jobs", status_code=status.HTTP_200_OK)
async def list_company_jobs(
    status_filter: Literal["DRAFT", "PENDING_REVIEW", "PUBLISHED", "REJECTED", "PAUSED", "CLOSED"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_EDIT)),
    db: AsyncSession = Depends(get_db),
):
    jobs, total = await JobRepository.list_employer_jobs(
        db=db, company_id=principal.company_id, status=status_filter, limit=limit, offset=offset
    )
    status_counts = await JobRepository.get_employer_job_status_counts(db=db, company_id=principal.company_id)
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "status_counts": status_counts,
        "items": [JobService.serialize_employer_job(j) for j in jobs],
    }


@router.patch("/jobs/{job_id}/status", status_code=status.HTTP_200_OK)
async def pause_or_close_job(
    job_id: UUID,
    payload: JobLifecycleStatusRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.JOB_PUBLISH)),
    db: AsyncSession = Depends(get_db),
):
    return await JobService.update_employer_job_lifecycle(
        db=db, company_id=principal.company_id, job_id=job_id, user=principal.user, payload=payload
    )