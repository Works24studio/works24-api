from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.notifications.schemas import MarkReadRequest
from app.platform.modules.notifications.service import NotificationService
from app.shared.guards.platform_guard import (
    get_current_platform_user,
    get_optional_platform_user,
)
from app.shared.models.user import User

router = APIRouter(prefix="/notifications", tags=["Universal Alerts & Notifications"])


@router.get("", status_code=status.HTTP_200_OK)
async def get_my_notifications(
    category: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
    portal: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await NotificationService.get_unified_feed(
        db=db,
        user=current_user,
        category=category,
        unread_only=unread_only,
        portal_hint=portal,
        limit=limit,
    )


@router.get("/unread-count", status_code=status.HTTP_200_OK)
async def get_my_unread_count(
    portal: str | None = Query(default=None),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    count = await NotificationService.get_unread_count(
        db=db, user=current_user, portal_hint=portal
    )
    return {"unread_count": count}


@router.post("/mark-read", status_code=status.HTTP_200_OK)
async def mark_notifications_read(
    payload: MarkReadRequest,
    portal: str | None = Query(default=None),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await NotificationService.mark_read(
        db=db,
        user=current_user,
        notification_id=payload.notification_id,
        announcement_id=payload.announcement_id,
        dismiss_banner=payload.dismiss_banner,
        mark_all=payload.mark_all,
        portal_hint=portal,
    )


@router.delete("/clear-all", status_code=status.HTTP_200_OK)
async def clear_all_notifications(
    portal: str | None = Query(default=None),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await NotificationService.clear_all(
        db=db,
        user=current_user,
        portal_hint=portal,
    )


@router.get("/banners", status_code=status.HTTP_200_OK)
async def get_active_system_banners(
    portal: str | None = Query(default=None),
    current_user: User | None = Depends(get_optional_platform_user),
    db: AsyncSession = Depends(get_db),
):
    banners = await NotificationService.get_active_banners(
        db=db, user=current_user, portal_hint=portal
    )
    return {"items": banners}