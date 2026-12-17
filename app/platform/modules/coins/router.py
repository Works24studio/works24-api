from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.coins.schemas import (
    CoinHistoryResponse,
    CoinPacksResponse,
    CreateCoinOrderRequest,
    CreateCoinOrderResponse,
    VerifyCoinOrderResponse,
)
from app.platform.modules.coins.service import CoinsService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/coins", tags=["Works24 Coins"])


@router.get("/packs", response_model=CoinPacksResponse, status_code=status.HTTP_200_OK)
async def get_coin_packs(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CoinsService.list_packs(db, current_user)


@router.get("/history", response_model=CoinHistoryResponse, status_code=status.HTTP_200_OK)
async def get_coin_history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CoinsService.get_history(db, current_user, limit=limit, offset=offset)


@router.post("/orders", response_model=CreateCoinOrderResponse, status_code=status.HTTP_201_CREATED)
async def create_coin_order(
    payload: CreateCoinOrderRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CoinsService.create_order(
        db=db,
        user=current_user,
        pack_code=payload.pack_code,
        return_document_id=payload.return_document_id,
    )


@router.get(
    "/orders/{order_id}/verify",
    response_model=VerifyCoinOrderResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_coin_order(
    order_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CoinsService.verify_order(db, current_user, order_id)