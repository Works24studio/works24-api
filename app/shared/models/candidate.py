import uuid
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"
    __table_args__ = (
        Index("ix_cand_profiles_status_mode_comp", "profile_status", "experience_mode", "completeness_score"),
        Index("ix_cand_profiles_status_city", "profile_status", "current_city"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )

    # Lifecycle & Mode
    profile_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="DRAFT", index=True  # DRAFT | ACTIVE
    )
    experience_mode: Mapped[str] = mapped_column(
        String(24), nullable=False, default="FRESHER", index=True  # FRESHER | EXPERIENCED
    )
    current_employment_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True  # WORKING | NOT_CURRENTLY_WORKING | STUDYING | SELF_EMPLOYED
    )

    # Basic Details
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    current_city: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    headline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    about_me: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)  # Private from employers by default

    # Computed Metrics
    total_experience_months: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completeness_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    cv_quality_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    cv_match_score: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Profile Photo, CV & Portfolio Links
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    photo_public_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cv_public_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cv_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cv_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    portfolio_github_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Job Preferences
    preferred_job_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_industries: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_employment_types: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    work_mode: Mapped[str | None] = mapped_column(
        String(24), nullable=True, index=True  # ON_SITE | HYBRID | REMOTE
    )
    preferred_work_locations: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    expected_annual_ctc_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    expected_annual_ctc_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    availability_type: Mapped[str | None] = mapped_column(
        String(24), nullable=True  # IMMEDIATE | NOTICE_PERIOD | SPECIFIC_DATE
    )
    notice_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available_from_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Legal & Freshness
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    profile_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="candidate_profile")
    experiences: Mapped[list["CandidateExperience"]] = relationship(
        back_populates="profile",
        cascade="all, delete-orphan",
        order_by=lambda: (
            CandidateExperience.is_current.desc(),
            CandidateExperience.start_year.desc(),
            CandidateExperience.start_month.desc(),
        ),
    )
    projects: Mapped[list["CandidateProject"]] = relationship(
        back_populates="profile",
        cascade="all, delete-orphan",
        order_by=lambda: (
            CandidateProject.is_ongoing.desc(),
            CandidateProject.start_year.desc().nullslast(),
            CandidateProject.start_month.desc().nullslast(),
        ),
    )
    educations: Mapped[list["CandidateEducation"]] = relationship(
        back_populates="profile",
        cascade="all, delete-orphan",
        order_by=lambda: CandidateEducation.graduation_year.desc(),
    )
    skills: Mapped[list["CandidateSkill"]] = relationship(
        back_populates="profile",
        cascade="all, delete-orphan",
        order_by=lambda: (
            CandidateSkill.is_pinned.desc(),
            CandidateSkill.canonical_name.asc(),
        ),
    )
    certifications: Mapped[list["CandidateCertification"]] = relationship(
        back_populates="profile",
        cascade="all, delete-orphan",
        order_by=lambda: CandidateCertification.issue_year.desc().nullslast(),
    )
    cv_analysis: Mapped["CandidateCvAnalysis | None"] = relationship(
        back_populates="profile",
        uselist=False,
        cascade="all, delete-orphan",
    )


class CandidateExperience(Base):
    __tablename__ = "candidate_experiences"
    __table_args__ = (
        Index("ix_cand_exp_profile_timeline", "candidate_profile_id", "is_current", "start_year"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    job_title: Mapped[str] = mapped_column(String(255), nullable=False)
    employment_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="FULL_TIME",  # FULL_TIME | PART_TIME | CONTRACT | TEMPORARY | FREELANCE | INTERNSHIP | APPRENTICESHIP
    )
    start_month: Mapped[int] = mapped_column(Integer, nullable=False)
    start_year: Mapped[int] = mapped_column(Integer, nullable=False)
    end_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Private from employers by default (Current Salary if is_current else Previous Salary)
    salary_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_frequency: Mapped[str | None] = mapped_column(String(16), nullable=True)  # PER_MONTH | PER_YEAR

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    profile: Mapped["CandidateProfile"] = relationship(back_populates="experiences")


class CandidateProject(Base):
    __tablename__ = "candidate_projects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    organisation_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    start_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_ongoing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    project_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    profile: Mapped["CandidateProfile"] = relationship(back_populates="projects")


class CandidateEducation(Base):
    __tablename__ = "candidate_educations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    qualification: Mapped[str] = mapped_column(String(150), nullable=False)
    institution: Mapped[str] = mapped_column(String(255), nullable=False)
    field_of_study: Mapped[str | None] = mapped_column(String(150), nullable=True)
    graduation_year: Mapped[int] = mapped_column(Integer, nullable=False)
    is_currently_studying: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    grade_value: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    profile: Mapped["CandidateProfile"] = relationship(back_populates="educations")


class CandidateSkill(Base):
    __tablename__ = "candidate_skills"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    raw_name: Mapped[str] = mapped_column(String(120), nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    profile: Mapped["CandidateProfile"] = relationship(back_populates="skills")


class CandidateCertification(Base):
    __tablename__ = "candidate_certifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    certification_name: Mapped[str] = mapped_column(String(255), nullable=False)
    issuing_organisation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issue_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credential_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    profile: Mapped["CandidateProfile"] = relationship(back_populates="certifications")