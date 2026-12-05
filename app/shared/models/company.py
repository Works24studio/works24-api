import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        Index("ix_companies_type_verify_status", "account_type", "verification_status", "profile_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    account_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="DIRECT_EMPLOYER",  # DIRECT_EMPLOYER | RECRUITMENT_AGENCY
    )
    verification_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="PENDING",  # PENDING | VERIFIED | REJECTED
        index=True,
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Profile Lifecycle (DRAFT | ACTIVE)
    profile_status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT", index=True)

    # Primary Representative Details (Private by default on public listings)
    representative_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    representative_job_title: Mapped[str | None] = mapped_column(String(150), nullable=True)
    work_email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    work_email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mobile_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    alternate_contact_number: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Organisation Details
    city: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    industries: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    company_size: Mapped[str | None] = mapped_column(String(32), nullable=True)  # Employer only
    recruitment_services: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)  # Agency only

    # Optional Branding & Online Presence
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_public_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    about: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Optional Hiring Plans
    usual_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    hiring_locations: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    planned_hires: Mapped[int | None] = mapped_column(Integer, nullable=True)  # Employer only
    recruiter_team_size: Mapped[str | None] = mapped_column(String(32), nullable=True)  # Agency only

    # Hiring Authorisation
    is_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    members: Mapped[list["CompanyMember"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    role_assignments: Mapped[list["UserRoleAssignment"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    clients: Mapped[list["AgencyClient"]] = relationship(
        back_populates="agency", cascade="all, delete-orphan"
    )


class CompanyMember(Base):
    __tablename__ = "company_members"
    __table_args__ = (
        UniqueConstraint("company_id", "user_id", name="uq_company_member"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_title: Mapped[str | None] = mapped_column(String(150), nullable=True)
    membership_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="ACTIVE",  # ACTIVE | INVITED | SUSPENDED
    )
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    company: Mapped["Company"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship(back_populates="company_memberships", foreign_keys=[user_id])


class AgencyClient(Base):
    """Registered client companies for Recruitment Agencies."""
    __tablename__ = "agency_clients"
    __table_args__ = (
        UniqueConstraint("agency_company_id", "client_name", name="uq_agency_client_name"),
        Index("ix_agency_clients_agency_verified", "agency_company_id", "is_verified"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    agency: Mapped["Company"] = relationship(back_populates="clients")