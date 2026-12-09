from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.candidate_governance.repository import CandidateGovernanceRepository
from app.admin.modules.candidate_governance.schemas import (
    AdminCandidateActionLogItem,
    AdminCandidateDetailResponse,
    AdminCandidateListItem,
    CandidateProfileModerationRequest,
)
from app.admin.modules.candidate_governance.service import CandidateGovernanceService
from app.admin.modules.crm_governance.schemas import (
    PermanentUserDeleteRequest,
    RevokeSuspensionRequest,
    UserAccountStatusUpdateRequest,
)
from app.admin.modules.crm_governance.service import AdminCrmGovernanceService
from app.core.database import get_db
from app.core.redis import cache_delete_pattern
from app.platform.modules.candidate.tenure_engine import format_tenure_label
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/candidates", tags=["Admin Candidate Governance"])


@router.get("", status_code=status.HTTP_200_OK)
async def list_candidates(
    profile_status: Literal["DRAFT", "ACTIVE"] | None = Query(default=None),
    experience_mode: Literal["FRESHER", "EXPERIENCED"] | None = Query(default=None),
    account_status: Literal["ACTIVE", "SUSPENDED"] | None = Query(default=None),
    city: str | None = Query(default=None),
    min_completeness: int | None = Query(default=None, ge=0, le=100),
    has_cv: bool | None = Query(default=None),
    q: str | None = Query(default=None, description="Search by name, email, phone, headline, or skill"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    rows, total = await CandidateGovernanceRepository.list_candidates(
        db=db,
        profile_status=profile_status,
        experience_mode=experience_mode,
        account_status=account_status,
        city=city,
        min_completeness=min_completeness,
        has_cv=has_cv,
        search=q,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            AdminCandidateListItem(
                profile_id=profile.id,
                user_id=user.id,
                full_name=profile.full_name,
                email=user.email,
                phone=user.phone,
                account_status=user.account_status,
                is_verified=user.is_verified,
                profile_status=profile.profile_status,
                experience_mode=profile.experience_mode,
                current_city=profile.current_city,
                total_experience_months=profile.total_experience_months,
                total_experience_label=format_tenure_label(profile.total_experience_months),
                completeness_score=profile.completeness_score,
                has_cv=bool(profile.cv_public_id),
                cv_quality_score=(
                    float(profile.cv_quality_score) if profile.cv_quality_score is not None else None
                ),
                cv_match_score=profile.cv_match_score,
                profile_updated_at=profile.profile_updated_at,
                created_at=profile.created_at,
            )
            for profile, user in rows
        ],
    }


@router.get("/{profile_id}", response_model=AdminCandidateDetailResponse, status_code=status.HTTP_200_OK)
async def get_candidate_detail(
    profile_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateGovernanceService.get_candidate_detail(db=db, profile_id=profile_id)


@router.get(
    "/{profile_id}/actions",
    response_model=list[AdminCandidateActionLogItem],
    status_code=status.HTTP_200_OK,
)
async def get_candidate_admin_actions(
    profile_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateGovernanceService.list_candidate_actions(db=db, profile_id=profile_id)


@router.patch(
    "/{profile_id}/status",
    response_model=AdminCandidateDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def moderate_candidate_profile_status(
    profile_id: UUID,
    payload: CandidateProfileModerationRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateGovernanceService.moderate_candidate_profile(
        db=db,
        profile_id=profile_id,
        admin_user=admin_user,
        payload=payload,
    )


@router.patch("/users/{user_id}/status", status_code=status.HTTP_200_OK)
async def suspend_or_activate_candidate_user(
    user_id: UUID,
    payload: UserAccountStatusUpdateRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    result = await AdminCrmGovernanceService.update_user_account_status(
        db=db,
        target_user_id=user_id,
        new_status=payload.account_status,
        reason=payload.reason,
        actor_admin=admin_user,
    )
    await cache_delete_pattern("admin:cand_gov:*")
    return result


@router.post("/users/{user_id}/revoke-suspension", status_code=status.HTTP_200_OK)
async def revoke_candidate_user_suspension(
    user_id: UUID,
    payload: RevokeSuspensionRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    result = await AdminCrmGovernanceService.update_user_account_status(
        db=db,
        target_user_id=user_id,
        new_status="ACTIVE",
        reason=payload.reason,
        actor_admin=admin_user,
    )
    await cache_delete_pattern("admin:cand_gov:*")
    return result


@router.delete("/users/{user_id}", status_code=status.HTTP_200_OK)
async def permanently_delete_candidate_user(
    user_id: UUID,
    payload: PermanentUserDeleteRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USER_STATUS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    result = await AdminCrmGovernanceService.permanently_delete_user(
        db=db,
        target_user_id=user_id,
        confirm_email=payload.confirm_email,
        reason=payload.reason,
        actor_admin=admin_user,
    )
    await cache_delete_pattern("admin:cand_gov:*")
    return result