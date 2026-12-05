from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.platform.modules.employer.constants import (
    COMPANY_SIZE_OPTIONS,
    RECRUITMENT_SERVICE_OPTIONS,
)


class HiringProfileDraftRequest(BaseModel):
    account_type: Literal["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"] | None = None

    representative_name: str | None = Field(default=None, max_length=255)
    representative_job_title: str | None = Field(default=None, max_length=150)
    work_email: EmailStr | None = None
    mobile_number: str | None = Field(default=None, max_length=32)
    alternate_contact_number: str | None = Field(default=None, max_length=32)

    organisation_name: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=120)
    industries: list[str] | None = None
    company_size: str | None = None
    recruitment_services: list[str] | None = None

    website: str | None = Field(default=None, max_length=500)
    linkedin_url: str | None = Field(default=None, max_length=500)
    about: str | None = Field(default=None, max_length=4000)

    usual_roles: list[str] | None = None
    hiring_locations: list[str] | None = None
    planned_hires: int | None = Field(default=None, ge=1, le=100000)
    recruiter_team_size: str | None = Field(default=None, max_length=32)

    is_authorized: bool | None = None


class HiringProfileSubmitRequest(BaseModel):
    account_type: Literal["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"]

    representative_name: str = Field(..., min_length=2, max_length=255)
    representative_job_title: str = Field(..., min_length=2, max_length=150)
    work_email: EmailStr
    mobile_number: str = Field(..., min_length=8, max_length=32, pattern=r"^\+?[0-9\s\-]{8,20}$")
    alternate_contact_number: str | None = Field(default=None, max_length=32)

    organisation_name: str = Field(..., min_length=2, max_length=255)
    city: str = Field(..., min_length=2, max_length=120)
    industries: list[str] = Field(..., min_length=1)
    company_size: str | None = None
    recruitment_services: list[str] = Field(default_factory=list)

    website: str | None = Field(default=None, max_length=500)
    linkedin_url: str | None = Field(default=None, max_length=500)
    about: str | None = Field(default=None, max_length=4000)

    usual_roles: list[str] = Field(default_factory=list)
    hiring_locations: list[str] = Field(default_factory=list)
    planned_hires: int | None = Field(default=None, ge=1, le=100000)
    recruiter_team_size: str | None = Field(default=None, max_length=32)

    is_authorized: bool
    accepted_terms_and_privacy: bool = True

    @field_validator("company_size", mode="before")
    @classmethod
    def normalize_company_size_dash(cls, v: str | None) -> str | None:
        if isinstance(v, str):
            normalized = v.strip().replace("-", "–")
            if normalized and normalized not in COMPANY_SIZE_OPTIONS:
                raise ValueError("Please choose a valid employee range from the list.")
            return normalized or None
        return v

    @field_validator("recruitment_services")
    @classmethod
    def validate_services(cls, v: list[str]) -> list[str]:
        invalid = [s for s in v if s not in RECRUITMENT_SERVICE_OPTIONS]
        if invalid:
            raise ValueError(f"Unsupported recruitment service selected: {', '.join(invalid)}.")
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def validate_polymorphic_account_type(self) -> "HiringProfileSubmitRequest":
        if not self.is_authorized:
            raise ValueError("Please confirm that you're authorized to hire for this organization.")
        if not self.accepted_terms_and_privacy:
            raise ValueError("Please accept the Terms of Use and Privacy Policy to continue.")

        if self.account_type == "DIRECT_EMPLOYER":
            if len(self.industries) != 1:
                raise ValueError("Direct Employers should select one primary industry.")
            if not self.company_size:
                raise ValueError("Please select your company size so we can tailor your hiring workspace.")
            self.recruitment_services = []
            self.recruiter_team_size = None

        elif self.account_type == "RECRUITMENT_AGENCY":
            if len(self.industries) < 1:
                raise ValueError("Please select at least one industry your agency serves.")
            if len(self.recruitment_services) < 1:
                raise ValueError("Please select at least one recruitment service your agency offers.")
            self.company_size = None
            self.planned_hires = None

        return self


class SwitchAccountTypeRequest(BaseModel):
    new_account_type: Literal["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"]


class HiringProfileResponse(BaseModel):
    id: UUID
    account_type: str
    profile_status: str
    verification_status: str
    rejection_reason: str | None

    representative_name: str | None
    representative_job_title: str | None
    work_email: str | None
    work_email_verified: bool
    mobile_number: str | None
    alternate_contact_number: str | None

    organisation_name: str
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
    can_create_jobs: bool = True
    next_cta_label: str
    created_at: datetime
    updated_at: datetime


class TeamMemberInviteRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    job_title: str = Field(..., min_length=2, max_length=150)
    role_name: Literal["EMPLOYER_ADMIN", "RECRUITER"] = "RECRUITER"


class TeamMemberResponse(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    job_title: str | None
    membership_status: str
    roles: list[str]


class AgencyClientCreateRequest(BaseModel):
    client_name: str = Field(..., min_length=2, max_length=255)
    industry: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=120)
    website: str | None = Field(default=None, max_length=500)


class AgencyClientResponse(BaseModel):
    id: UUID
    client_name: str
    industry: str | None
    city: str | None
    website: str | None
    is_verified: bool
    created_at: datetime