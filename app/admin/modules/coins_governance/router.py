from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.coins_governance.schemas import (
    AdminCoinAdjustRequest,
    AdminCoinAdjustResponse,
    AdminCoinOrdersListResponse,
    AdminCoinsSummaryResponse,
    AdminCoinWalletsResponse,
)
from app.admin.modules.coins_governance.service import AdminCoinsGovernanceService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/coins", tags=["Super Admin Candidate Coins Governance"])


@router.get("/summary", response_model=AdminCoinsSummaryResponse, status_code=status.HTTP_200_OK)
async def get_coins_summary(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCoinsGovernanceService.get_summary(db)


@router.get("/orders", response_model=AdminCoinOrdersListResponse, status_code=status.HTTP_200_OK)
async def list_coin_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCoinsGovernanceService.list_orders(
        db=db, status_filter=status_filter, q=q, limit=limit, offset=offset
    )


@router.get("/wallets", response_model=AdminCoinWalletsResponse, status_code=status.HTTP_200_OK)
async def list_coin_wallets(
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCoinsGovernanceService.list_wallets(
        db=db, q=q, limit=limit, offset=offset
    )


@router.post(
    "/wallets/{user_id}/adjust",
    response_model=AdminCoinAdjustResponse,
    status_code=status.HTTP_200_OK,
)
async def adjust_candidate_coin_wallet(
    user_id: UUID,
    payload: AdminCoinAdjustRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminCoinsGovernanceService.adjust_wallet(
        db=db, target_user_id=user_id, admin_user=admin_user, payload=payload
    )