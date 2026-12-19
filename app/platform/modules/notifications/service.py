from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import cache_delete_pattern, get_redis
from app.shared.models.notification import (
    AnnouncementUserRead,
    SystemAnnouncement,
    UserNotification,
)
from app.shared.models.user import User


def _resolve_user_audiences(user: User | None, portal_hint: str | None = None) -> list[str]:
    if user is None:
        return ["ALL", "GUESTS"]

    audiences = {"ALL"}
    hint = (portal_hint or "").upper()
    if hint == "CANDIDATE":
        audiences.add("CANDIDATES")
    elif hint == "EMPLOYER":
        audiences.update({"EMPLOYERS", "AGENCIES"})
    elif hint == "ADMIN":
        audiences.add("ADMINS")
    else:
        audiences.update({"CANDIDATES", "EMPLOYERS", "AGENCIES"})
    return list(audiences)


class NotificationService:
    @staticmethod
    async def emit(
        db: AsyncSession,
        *,
        user_id: UUID,
        title: str,
        message: str,
        category: str = "SYSTEM",
        severity: str = "INFO",
        action_url: str | None = None,
        company_id: UUID | None = None,
        realm: str = "PLATFORM",
        metadata_json: dict | None = None,
        commit: bool = False,
    ) -> UserNotification:
        """Creates a personal notification for a user and clears their unread badge cache."""
        notif = UserNotification(
            user_id=user_id,
            company_id=company_id,
            realm=realm,
            category=category,
            severity=severity,
            title=title[:180],
            message=message,
            action_url=action_url,
            metadata_json=metadata_json,
        )
        db.add(notif)
        if commit:
            await db.commit()
        else:
            await db.flush()

        try:
            r = get_redis()
            await r.delete(f"notif:unread:{user_id}")
        except Exception:
            pass
        return notif

    @staticmethod
    async def emit_bulk(
        db: AsyncSession,
        *,
        user_ids: list[UUID],
        title: str,
        message: str,
        category: str = "JOB",
        severity: str = "INFO",
        action_url: str | None = None,
        company_id: UUID | None = None,
        realm: str = "PLATFORM",
        metadata_json: dict | None = None,
        commit: bool = False,
    ) -> int:
        """Emits the same alert to multiple users in one batch."""
        unique_ids = list(dict.fromkeys(user_ids))
        if not unique_ids:
            return 0

        rows = [
            UserNotification(
                user_id=uid,
                company_id=company_id,
                realm=realm,
                category=category,
                severity=severity,
                title=title[:180],
                message=message,
                action_url=action_url,
                metadata_json=metadata_json,
            )
            for uid in unique_ids
        ]
        db.add_all(rows)
        if commit:
            await db.commit()
        else:
            await db.flush()

        try:
            r = get_redis()
            keys = [f"notif:unread:{uid}" for uid in unique_ids]
            if keys:
                await r.delete(*keys)
        except Exception:
            pass
        return len(rows)

    @staticmethod
    def _active_announcements_filter(now: datetime, audiences: list[str]):
        return and_(
            SystemAnnouncement.is_active.is_(True),
            SystemAnnouncement.target_audience.in_(audiences),
            or_(SystemAnnouncement.starts_at.is_(None), SystemAnnouncement.starts_at <= now),
            or_(SystemAnnouncement.expires_at.is_(None), SystemAnnouncement.expires_at > now),
        )

    @staticmethod
    async def get_unread_count(
        db: AsyncSession,
        user: User,
        portal_hint: str | None = None,
    ) -> int:
        cache_key = f"notif:unread:{user.id}"
        try:
            r = get_redis()
            cached = await r.get(cache_key)
            if cached is not None:
                return int(cached)
        except Exception:
            pass

        now = datetime.now(timezone.utc)
        audiences = _resolve_user_audiences(user, portal_hint)

        personal_unread = int(
            (
                await db.execute(
                    select(func.count(UserNotification.id)).where(
                        UserNotification.user_id == user.id,
                        UserNotification.is_read.is_(False),
                    )
                )
            ).scalar_one()
            or 0
        )

        ann_unread = int(
            (
                await db.execute(
                    select(func.count(SystemAnnouncement.id))
                    .outerjoin(
                        AnnouncementUserRead,
                        and_(
                            AnnouncementUserRead.announcement_id == SystemAnnouncement.id,
                            AnnouncementUserRead.user_id == user.id,
                        ),
                    )
                    .where(
                        NotificationService._active_announcements_filter(now, audiences),
                        AnnouncementUserRead.read_at.is_(None),
                    )
                )
            ).scalar_one()
            or 0
        )

        total = personal_unread + ann_unread
        try:
            r = get_redis()
            await r.set(cache_key, str(total), ex=60)
        except Exception:
            pass
        return total

    @staticmethod
    async def get_unified_feed(
        db: AsyncSession,
        user: User,
        *,
        category: str | None = None,
        unread_only: bool = False,
        portal_hint: str | None = None,
        limit: int = 30,
    ) -> dict:
        now = datetime.now(timezone.utc)
        audiences = _resolve_user_audiences(user, portal_hint)

        # 1. Personal notifications
        personal_stmt = select(UserNotification).where(UserNotification.user_id == user.id)
        if category and category.upper() != "ALL":
            personal_stmt = personal_stmt.where(UserNotification.category == category.upper())
        if unread_only:
            personal_stmt = personal_stmt.where(UserNotification.is_read.is_(False))
        personal_stmt = personal_stmt.order_by(UserNotification.created_at.desc()).limit(limit)
        personal_rows = list((await db.execute(personal_stmt)).scalars().all())

        # 2. Targeted active announcements (excluding cleared ones)
        ann_stmt = (
            select(SystemAnnouncement, AnnouncementUserRead)
            .outerjoin(
                AnnouncementUserRead,
                and_(
                    AnnouncementUserRead.announcement_id == SystemAnnouncement.id,
                    AnnouncementUserRead.user_id == user.id,
                ),
            )
            .where(
                NotificationService._active_announcements_filter(now, audiences),
                AnnouncementUserRead.cleared_at.is_(None),
            )
            .order_by(SystemAnnouncement.created_at.desc())
            .limit(15)
        )
        if category and category.upper() != "ALL":
            ann_stmt = ann_stmt.where(SystemAnnouncement.category == category.upper())
        ann_rows = (await db.execute(ann_stmt)).all()

        merged: list[dict] = []
        for n in personal_rows:
            merged.append(
                {
                    "id": str(n.id),
                    "source": "NOTIFICATION",
                    "category": n.category,
                    "severity": n.severity,
                    "title": n.title,
                    "message": n.message,
                    "cta_label": None,
                    "action_url": n.action_url,
                    "is_read": n.is_read,
                    "created_at": n.created_at.isoformat(),
                    "_sort_ts": n.created_at,
                }
            )

        for ann, read_rec in ann_rows:
            is_read = bool(read_rec and read_rec.read_at is not None)
            if unread_only and is_read:
                continue
            merged.append(
                {
                    "id": str(ann.id),
                    "source": "ANNOUNCEMENT",
                    "category": ann.category,
                    "severity": ann.severity,
                    "title": ann.title,
                    "message": ann.message,
                    "cta_label": ann.cta_label,
                    "action_url": ann.action_url,
                    "is_read": is_read,
                    "created_at": ann.created_at.isoformat(),
                    "_sort_ts": ann.created_at,
                }
            )

        merged.sort(key=lambda x: x["_sort_ts"], reverse=True)
        for item in merged:
            item.pop("_sort_ts", None)

        unread_count = await NotificationService.get_unread_count(db, user, portal_hint)
        return {
            "unread_count": unread_count,
            "items": merged[:limit],
        }

    @staticmethod
    async def mark_read(
        db: AsyncSession,
        user: User,
        *,
        notification_id: UUID | None = None,
        announcement_id: UUID | None = None,
        dismiss_banner: bool = False,
        mark_all: bool = False,
        portal_hint: str | None = None,
    ) -> dict:
        now = datetime.now(timezone.utc)

        if mark_all:
            await db.execute(
                update(UserNotification)
                .where(
                    UserNotification.user_id == user.id,
                    UserNotification.is_read.is_(False),
                )
                .values(is_read=True, read_at=now)
            )
            audiences = _resolve_user_audiences(user, portal_hint)
            active_ann_ids = list(
                (
                    await db.execute(
                        select(SystemAnnouncement.id).where(
                            NotificationService._active_announcements_filter(now, audiences)
                        )
                    )
                )
                .scalars()
                .all()
            )
            for aid in active_ann_ids:
                stmt = (
                    pg_insert(AnnouncementUserRead)
                    .values(announcement_id=aid, user_id=user.id, read_at=now)
                    .on_conflict_do_update(
                        constraint="uq_announcement_user_read",
                        set_={"read_at": now},
                    )
                )
                await db.execute(stmt)

        elif notification_id:
            await db.execute(
                update(UserNotification)
                .where(
                    UserNotification.id == notification_id,
                    UserNotification.user_id == user.id,
                )
                .values(is_read=True, read_at=now)
            )

        elif announcement_id:
            values = {"announcement_id": announcement_id, "user_id": user.id, "read_at": now}
            update_set = {"read_at": now}
            if dismiss_banner:
                values["dismissed_banner_at"] = now
                update_set["dismissed_banner_at"] = now

            stmt = (
                pg_insert(AnnouncementUserRead)
                .values(**values)
                .on_conflict_do_update(
                    constraint="uq_announcement_user_read",
                    set_=update_set,
                )
            )
            await db.execute(stmt)

        await db.commit()
        try:
            r = get_redis()
            await r.delete(f"notif:unread:{user.id}")
        except Exception:
            pass

        new_unread = await NotificationService.get_unread_count(db, user, portal_hint)
        return {"status": "ok", "unread_count": new_unread}

    @staticmethod
    async def clear_all(
        db: AsyncSession,
        user: User,
        portal_hint: str | None = None,
    ) -> dict:
        """
        Hard-deletes all personal user_notifications for this user to keep the DB clean,
        and marks active shared announcements as read, dismissed, and cleared for this user only.
        """
        now = datetime.now(timezone.utc)

        del_res = await db.execute(
            delete(UserNotification).where(UserNotification.user_id == user.id)
        )
        deleted_count = del_res.rowcount or 0

        audiences = _resolve_user_audiences(user, portal_hint)
        active_ann_ids = list(
            (
                await db.execute(
                    select(SystemAnnouncement.id).where(
                        NotificationService._active_announcements_filter(now, audiences)
                    )
                )
            )
            .scalars()
            .all()
        )
        for aid in active_ann_ids:
            stmt = (
                pg_insert(AnnouncementUserRead)
                .values(
                    announcement_id=aid,
                    user_id=user.id,
                    read_at=now,
                    dismissed_banner_at=now,
                    cleared_at=now,
                )
                .on_conflict_do_update(
                    constraint="uq_announcement_user_read",
                    set_={
                        "read_at": now,
                        "dismissed_banner_at": now,
                        "cleared_at": now,
                    },
                )
            )
            await db.execute(stmt)

        await db.commit()
        try:
            r = get_redis()
            await r.delete(f"notif:unread:{user.id}")
        except Exception:
            pass

        return {
            "status": "ok",
            "deleted_count": deleted_count,
            "unread_count": 0,
        }

    @staticmethod
    async def get_active_banners(
        db: AsyncSession,
        user: User | None = None,
        portal_hint: str | None = None,
    ) -> list[dict]:
        now = datetime.now(timezone.utc)
        audiences = _resolve_user_audiences(user, portal_hint)

        if user is None:
            rows = list(
                (
                    await db.execute(
                        select(SystemAnnouncement)
                        .where(
                            NotificationService._active_announcements_filter(now, audiences),
                            SystemAnnouncement.show_top_banner.is_(True),
                        )
                        .order_by(SystemAnnouncement.created_at.desc())
                        .limit(3)
                    )
                )
                .scalars()
                .all()
            )
            return [
                {
                    "id": str(a.id),
                    "category": a.category,
                    "severity": a.severity,
                    "title": a.title,
                    "message": a.message,
                    "cta_label": a.cta_label,
                    "action_url": a.action_url,
                }
                for a in rows
            ]

        rows = (
            await db.execute(
                select(SystemAnnouncement, AnnouncementUserRead)
                .outerjoin(
                    AnnouncementUserRead,
                    and_(
                        AnnouncementUserRead.announcement_id == SystemAnnouncement.id,
                        AnnouncementUserRead.user_id == user.id,
                    ),
                )
                .where(
                    NotificationService._active_announcements_filter(now, audiences),
                    SystemAnnouncement.show_top_banner.is_(True),
                    AnnouncementUserRead.dismissed_banner_at.is_(None),
                )
                .order_by(SystemAnnouncement.created_at.desc())
                .limit(3)
            )
        ).all()

        return [
            {
                "id": str(a.id),
                "category": a.category,
                "severity": a.severity,
                "title": a.title,
                "message": a.message,
                "cta_label": a.cta_label,
                "action_url": a.action_url,
            }
            for a, _ in rows
        ]