from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.platform_ops.schemas import (
    AiUsageSummaryResponse,
    PlatformSettingsPayload,
)
from app.admin.modules.platform_ops.service import AdminPlatformOpsService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(tags=["Super Admin AI & Platform Settings"])


@router.get(
    "/ai/usage-summary",
    response_model=AiUsageSummaryResponse,
    status_code=status.HTTP_200_OK,
)
async def get_ai_usage_summary(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminPlatformOpsService.get_ai_usage_summary(db=db)


@router.get(
    "/settings",
    response_model=PlatformSettingsPayload,
    status_code=status.HTTP_200_OK,
)
async def get_platform_settings(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
):
    return await AdminPlatformOpsService.get_platform_settings()


@router.put(
    "/settings",
    response_model=PlatformSettingsPayload,
    status_code=status.HTTP_200_OK,
)
async def update_platform_settings(
    payload: PlatformSettingsPayload,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await AdminPlatformOpsService.update_platform_settings(
        db=db,
        admin_user=admin_user,
        payload=payload,
    )