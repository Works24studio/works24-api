from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


class AdminCompanyListItem(BaseModel):
    id: UUID
    name: str
    account_type: str
    profile_status: str
    verification_status: str
    city: str | None
    industries: list[str]
    representative_name: str | None
    work_email: str | None
    work_email_verified: bool
    is_authorized: bool
    created_at: datetime


class AdminCompanyMemberItem(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    phone: str | None
    account_status: str
    job_title: str | None
    membership_status: str
    roles: list[str]


class AdminAgencyClientItem(BaseModel):
    id: UUID
    client_name: str
    industry: str | None
    city: str | None
    website: str | None
    is_verified: bool
    created_at: datetime


class AdminCompanyDetailResponse(BaseModel):
    id: UUID
    name: str
    account_type: str
    profile_status: str
    verification_status: str
    rejection_reason: str | None

    # Full unmasked representative contact details (Admin eyes only)
    representative_name: str | None
    representative_job_title: str | None
    work_email: str | None
    work_email_verified: bool
    mobile_number: str | None
    alternate_contact_number: str | None

    city: str | None
    industries: list[str]
    company_size: str | None
    recruitment_services: list[str]

    website: str | None
    logo_url: str | None
    linkedin_url: str | None
    about: str | None

    usual_roles: list[str]
    hiring_locations: list[str]
    planned_hires: int | None
    recruiter_team_size: str | None

    is_authorized: bool
    terms_accepted_at: datetime | None
    created_at: datetime
    updated_at: datetime

    members: list[AdminCompanyMemberItem]
    agency_clients: list[AdminAgencyClientItem]


class CompanyVerificationRequest(BaseModel):
    status: Literal["VERIFIED", "REJECTED", "PENDING"]
    rejection_reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_reason_on_rejection(self) -> "CompanyVerificationRequest":
        if self.status == "REJECTED" and not (self.rejection_reason and self.rejection_reason.strip()):
            raise ValueError("A rejection_reason is required when rejecting an organisation.")
        if self.status != "REJECTED":
            self.rejection_reason = None
        return self


class AgencyClientVerificationRequest(BaseModel):
    is_verified: bool


class UserAccountStatusRequest(BaseModel):
    account_status: Literal["ACTIVE", "SUSPENDED"]
    reason: str = Field(..., min_length=5, max_length=500, description="Mandatory reason for suspending or reinstating.")

    @field_validator("reason")
    @classmethod
    def check_non_empty_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Please provide a clear reason (at least 5 characters).")
        return cleaned


class RevokeSuspensionRequest(BaseModel):
    reason: str = Field(
        default="Suspension revoked by administrator.",
        min_length=5,
        max_length=500,
    )

    @field_validator("reason")
    @classmethod
    def check_non_empty_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Please provide a clear reason for revoking the suspension.")
        return cleaned


class PermanentUserDeleteRequest(BaseModel):
    confirm_email: EmailStr
    reason: str = Field(..., min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def check_non_empty_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 8:
            raise ValueError("Please provide a clear data-retention or compliance reason (at least 8 characters).")
        return cleaned


class AuditLogResponse(BaseModel):
    id: UUID
    actor_user_id: UUID | None
    actor_email: str | None
    action: str
    resource_type: str
    resource_id: UUID | None
    created_at: datetime