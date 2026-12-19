from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserNotification(Base):
    """Personal per-user alert feed (new job matches, ATS updates, support, billing, coins)."""

    __tablename__ = "user_notifications"
    __table_args__ = (
        Index("ix_user_notifications_user_read_created", "user_id", "is_read", "created_at"),
        Index("ix_user_notifications_company_created", "company_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    company_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True,
    )
    realm: Mapped[str] = mapped_column(String(20), nullable=False, default="PLATFORM")  # PLATFORM | ADMIN
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="SYSTEM"
    )  # JOB | ATS | FEATURE | BILLING | SUPPORT | SYSTEM
    severity: Mapped[str] = mapped_column(
        String(20), nullable=False, default="INFO"
    )  # INFO | SUCCESS | WARNING | URGENT
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    action_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


class SystemAnnouncement(Base):
    """Admin-authored broadcast alerts (new features, system updates, maintenance, news)."""

    __tablename__ = "system_announcements"
    __table_args__ = (
        Index("ix_system_announcements_active_audience", "is_active", "target_audience", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ANNOUNCEMENT"
    )  # NEW_FEATURE | SYSTEM_UPDATE | ANNOUNCEMENT | MAINTENANCE | PROMO
    severity: Mapped[str] = mapped_column(
        String(20), nullable=False, default="INFO"
    )  # INFO | SUCCESS | WARNING | URGENT
    target_audience: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ALL"
    )  # ALL | CANDIDATES | EMPLOYERS | AGENCIES | ADMINS | GUESTS
    show_top_banner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cta_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    action_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_by_admin_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class AnnouncementUserRead(Base):
    """Tracks which system announcements a user has read, dismissed, or cleared."""

    __tablename__ = "announcement_user_reads"
    __table_args__ = (
        UniqueConstraint("announcement_id", "user_id", name="uq_announcement_user_read"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    announcement_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("system_announcements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_banner_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cleared_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )