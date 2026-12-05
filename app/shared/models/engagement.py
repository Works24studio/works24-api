import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class SavedJob(Base):
    __tablename__ = "saved_jobs"
    __table_args__ = (
        UniqueConstraint("candidate_profile_id", "job_id", name="uq_saved_job_candidate_job"),
        Index("ix_saved_jobs_profile_saved_at", "candidate_profile_id", "saved_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    personal_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    saved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    job: Mapped["Job"] = relationship()


class CandidateJobAlert(Base):
    __tablename__ = "candidate_job_alerts"
    __table_args__ = (
        Index("ix_cand_job_alerts_profile_active", "candidate_profile_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alert_name: Mapped[str] = mapped_column(String(100), nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_cities: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    work_modes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    employment_types: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    min_ctc_lpa: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    min_experience_years: Mapped[float | None] = mapped_column(Numeric(4, 1), nullable=True)
    max_experience_years: Mapped[float | None] = mapped_column(Numeric(4, 1), nullable=True)
    frequency: Mapped[str] = mapped_column(String(16), nullable=False, default="DAILY")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CandidateVisibilitySetting(Base):
    __tablename__ = "candidate_visibility_settings"

    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    visibility_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE_LOOKING")
    blocked_company_domains: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    daily_ai_digest_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    application_status_emails_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CandidateProfileView(Base):
    __tablename__ = "candidate_profile_views"
    __table_args__ = (
        Index("ix_cand_profile_views_profile_viewed_at", "candidate_profile_id", "viewed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    viewer_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    viewer_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    view_source: Mapped[str] = mapped_column(String(32), nullable=False, default="ATS_APPLICATION_REVIEW")
    viewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    viewer_company: Mapped["Company | None"] = relationship()