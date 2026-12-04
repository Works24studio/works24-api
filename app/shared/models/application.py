import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class JobApplication(Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("job_id", "candidate_profile_id", name="uq_job_candidate_application"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Immutable Point-in-Time Snapshot (Compliance & Audit)
    cv_public_id_snapshot: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cv_filename_snapshot: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cover_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_ctc_lpa: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    notice_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)

    ai_match_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    ai_match_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    skill_gap_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    # ATS Pipeline Status
    # APPLIED | VIEWED | SHORTLISTED | INTERVIEW_SCHEDULED | OFFERED | HIRED | REJECTED | WITHDRAWN
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="APPLIED", index=True)

    viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    shortlisted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interview_scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interview_details_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    rejection_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recruiter_internal_notes: Mapped[str | None] = mapped_column(Text, nullable=True)  # Hidden from candidates

    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    job: Mapped["Job"] = relationship()
    candidate_profile: Mapped["CandidateProfile"] = relationship()
    events: Mapped[list["ApplicationStatusEvent"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="ApplicationStatusEvent.created_at.asc()",
    )


class ApplicationStatusEvent(Base):
    __tablename__ = "application_status_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    candidate_visible_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    email_dispatched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    application: Mapped["JobApplication"] = relationship(back_populates="events")