import uuid
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class AgencyClientCompany(Base):
    __tablename__ = "agency_client_companies"
    __table_args__ = (
        Index("ix_agency_client_companies_agency_active", "agency_company_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_name: Mapped[str] = mapped_column(String(255), nullable=False)
    client_industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    client_city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    client_website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_workplace_exp", "status", "workplace_type", "experience_range"),
        Index("ix_jobs_company_status_updated", "company_id", "status", "updated_at"),
        Index("ix_jobs_status_published", "status", "published_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Organisation & Agency Visibility
    hiring_account_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DIRECT_EMPLOYER"  # DIRECT_EMPLOYER | RECRUITMENT_AGENCY
    )
    client_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agency_client_companies.id", ondelete="SET NULL"), nullable=True
    )
    is_client_confidential: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Job Details
    job_title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    department: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    workforce_track: Mapped[str | None] = mapped_column(String(64), nullable=True)
    number_of_openings: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    employment_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True  # FULL_TIME | PART_TIME | CONTRACT | INTERNSHIP
    )
    workplace_type: Mapped[str | None] = mapped_column(
        String(24), nullable=True, index=True  # ONSITE | HYBRID | REMOTE
    )
    job_location: Mapped[str | None] = mapped_column(String(150), nullable=True, index=True)
    remote_location_restriction: Mapped[str | None] = mapped_column(String(255), nullable=True)
    application_deadline: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    job_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Candidate Requirements
    experience_range: Mapped[str | None] = mapped_column(
        String(24), nullable=True, index=True  # FRESHER | 0_1 | 1_3 | 3_5 | 5_10 | 10_PLUS
    )
    target_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    educational_qualification: Mapped[str | None] = mapped_column(String(150), nullable=True)
    max_notice_period: Mapped[str | None] = mapped_column(
        String(32), nullable=True  # IMMEDIATE | UP_TO_15_DAYS | UP_TO_30_DAYS | UP_TO_60_DAYS | ANY
    )
    required_languages: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    industry_experience: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    travel_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Pay & Work Schedule
    salary_min_lpa: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    salary_max_lpa: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    working_days: Mapped[str | None] = mapped_column(String(24), nullable=True)  # FIVE_DAYS | SIX_DAYS | OTHER
    work_shift: Mapped[str | None] = mapped_column(String(24), nullable=True)    # DAY | NIGHT | ROTATIONAL
    benefits_and_perks: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)

    # Moderation & Lifecycle State
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="DRAFT",
        index=True,  # DRAFT | PENDING_REVIEW | PUBLISHED | REJECTED | PAUSED | CLOSED
    )
    moderation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    views_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    applications_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    company: Mapped["Company"] = relationship()
    client_company: Mapped["AgencyClientCompany | None"] = relationship()


class CandidateJobAlertPreference(Base):
    __tablename__ = "candidate_job_alert_preferences"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    frequency: Mapped[str] = mapped_column(String(16), nullable=False, default="DAILY")  # DAILY | WEEKLY
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )