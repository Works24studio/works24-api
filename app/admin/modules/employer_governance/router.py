from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.employer_governance.repository import EmployerGovernanceRepository
from app.admin.modules.employer_governance.schemas import (
    AdminAgencyClientItem,
    AdminCompanyDetailResponse,
    AdminCompanyListItem,
    AgencyClientVerificationRequest,
    AuditLogResponse,
    CompanyVerificationRequest,
    PermanentUserDeleteRequest,
    RevokeSuspensionRequest,
    UserAccountStatusRequest,
)
from app.admin.modules.employer_governance.service import EmployerGovernanceService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(tags=["Admin Employer Governance & Audit"])


@router.get("/employers", status_code=status.HTTP_200_OK)
async def list_organisations(
    verification_status: Literal["PENDING", "VERIFIED", "REJECTED"] | None = Query(default=None),
    account_type: Literal["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"] | None = Query(default=None),
    profile_status: Literal["DRAFT", "ACTIVE"] | None = Query(default=None),
    q: str | None = Query(default=None, description="Search by organisation name or work email"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_COMPANIES_VERIFY)),
    db: AsyncSession = Depends(get_db),
):
    items, total = await EmployerGovernanceRepository.list_companies(
        db=db,
        verification_status=verification_status,
        account_type=account_type,
        profile_status=profile_status,
        search=q,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            AdminCompanyListItem(
                id=c.id,
                name=c.name,
                account_type=c.account_type,
                profile_status=c.profile_status,
                verification_status=c.verification_status,
                city=c.city,
                industries=c.industries or [],
                representative_name=c.representative_name,
                work_email=c.work_email,
                work_email_verified=c.work_email_verified,
                is_authorized=c.is_authorized,
                created_at=c.created_at,
            )
            for c in items
        ],
    }


@router.get("/employers/{company_id}", response_model=AdminCompanyDetailResponse, status_code=status.HTTP_200_OK)
async def get_organisation_detail(
    company_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_COMPANIES_VERIFY)),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerGovernanceService.get_company_detail(db=db, company_id=company_id)


@router.patch("/employers/{company_id}/verify", response_model=AdminCompanyDetailResponse, status_code=status.HTTP_200_OK)
async def verify_or_reject_organisation(
    company_id: UUID,
    payload: CompanyVerificationRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_COMPANIES_VERIFY)),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerGovernanceService.verify_company(
        db=db,
        company_id=company_id,
        admin_user=admin_user,
        payload=payload,
    )


@router.patch(
    "/employers/agency-clients/{client_id}/verify",
    response_model=AdminAgencyClientItem,
    status_code=status.HTTP_200_OK,
)
async def verify_agency_client_company(
    client_id: UUID,
    payload: AgencyClientVerificationRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_COMPANIES_VERIFY)),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerGovernanceService.verify_agency_client(
        db=db,
        client_id=client_id,
        admin_user=admin_user,
        is_verified=payload.is_verified,
    )


@router.patch("/users/{user_id}/status", status_code=status.HTTP_200_OK)
async def suspend_or_activate_user(
    user_id: UUID,
    payload: UserAccountStatusRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerGovernanceService.update_user_account_status(
        db=db,
        target_user_id=user_id,
        admin_user=admin_user,
        payload=payload,
    )


@router.post("/users/{user_id}/revoke-suspension", status_code=status.HTTP_200_OK)
async def revoke_user_suspension(
    user_id: UUID,
    payload: RevokeSuspensionRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerGovernanceService.update_user_account_status(
        db=db,
        target_user_id=user_id,
        admin_user=admin_user,
        payload=UserAccountStatusRequest(account_status="ACTIVE", reason=payload.reason),
    )


@router.delete("/users/{user_id}", status_code=status.HTTP_200_OK)
async def permanently_delete_user(
    user_id: UUID,
    payload: PermanentUserDeleteRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerGovernanceService.permanently_delete_user(
        db=db,
        target_user_id=user_id,
        admin_user=admin_user,
        payload=payload,
    )


@router.get("/audit-logs", status_code=status.HTTP_200_OK)
async def list_system_audit_logs(
    resource_type: str | None = Query(default=None, description="e.g. AUTH, COMPANY, USER, AGENCY_CLIENT"),
    action: str | None = Query(default=None, description="Partial or full action code"),
    actor_user_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    items, total = await EmployerGovernanceRepository.list_audit_logs(
        db=db,
        resource_type=resource_type,
        action=action,
        actor_user_id=actor_user_id,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [AuditLogResponse(**item) for item in items],
    }