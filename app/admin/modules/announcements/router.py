from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.announcements.schemas import (
    AnnouncementCreateRequest,
    AnnouncementUpdateRequest,
)
from app.core.audit import log_audit_event
from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.core.redis import cache_delete_pattern
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.notification import SystemAnnouncement
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/announcements", tags=["Admin System Announcements"])


def _serialize(a: SystemAnnouncement) -> dict:
    return {
        "id": str(a.id),
        "title": a.title,
        "message": a.message,
        "category": a.category,
        "severity": a.severity,
        "target_audience": a.target_audience,
        "show_top_banner": a.show_top_banner,
        "cta_label": a.cta_label,
        "action_url": a.action_url,
        "is_active": a.is_active,
        "starts_at": a.starts_at.isoformat() if a.starts_at else None,
        "expires_at": a.expires_at.isoformat() if a.expires_at else None,
        "created_at": a.created_at.isoformat(),
    }


@router.get("", status_code=status.HTTP_200_OK)
async def list_announcements(
    active_only: bool = Query(default=False),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(SystemAnnouncement).order_by(SystemAnnouncement.created_at.desc()).limit(100)
    if active_only:
        stmt = stmt.where(SystemAnnouncement.is_active.is_(True))
    rows = list((await db.execute(stmt)).scalars().all())
    return {"items": [_serialize(r) for r in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_announcement(
    payload: AnnouncementCreateRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    ann = SystemAnnouncement(
        **payload.model_dump(),
        created_by_admin_id=admin_user.id,
    )
    db.add(ann)
    await db.flush()
    await log_audit_event(
        db=db,
        actor_user_id=admin_user.id,
        action="ADMIN_ANNOUNCEMENT_CREATED",
        resource_type="SYSTEM_ANNOUNCEMENT",
        resource_id=ann.id,
    )
    await db.commit()
    await cache_delete_pattern("notif:unread:*")
    return _serialize(ann)


@router.patch("/{announcement_id}", status_code=status.HTTP_200_OK)
async def update_announcement(
    announcement_id: UUID,
    payload: AnnouncementUpdateRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    ann = (
        await db.execute(
            select(SystemAnnouncement).where(SystemAnnouncement.id == announcement_id)
        )
    ).scalar_one_or_none()
    if not ann:
        raise ResourceNotFoundError("Announcement not found.")

    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(ann, field, val)

    await log_audit_event(
        db=db,
        actor_user_id=admin_user.id,
        action="ADMIN_ANNOUNCEMENT_UPDATED",
        resource_type="SYSTEM_ANNOUNCEMENT",
        resource_id=ann.id,
    )
    await db.commit()
    await cache_delete_pattern("notif:unread:*")
    return _serialize(ann)


@router.delete("/{announcement_id}", status_code=status.HTTP_200_OK)
async def delete_announcement(
    announcement_id: UUID,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    ann = (
        await db.execute(
            select(SystemAnnouncement).where(SystemAnnouncement.id == announcement_id)
        )
    ).scalar_one_or_none()
    if not ann:
        raise ResourceNotFoundError("Announcement not found.")

    await db.delete(ann)
    await log_audit_event(
        db=db,
        actor_user_id=admin_user.id,
        action="ADMIN_ANNOUNCEMENT_DELETED",
        resource_type="SYSTEM_ANNOUNCEMENT",
        resource_id=announcement_id,
    )
    await db.commit()
    await cache_delete_pattern("notif:unread:*")
    return {"status": "deleted", "id": str(announcement_id)}