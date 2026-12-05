from datetime import date, datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class AdminCandidateActionLogItem(BaseModel):
    id: UUID
    actor_user_id: UUID | None
    action: str
    resource_type: str
    resource_id: UUID | None
    ip_address: str | None = None
    created_at: datetime


class AdminCandidateCvSnapshot(BaseModel):
    has_cv: bool
    cv_filename: str | None = None
    cv_uploaded_at: datetime | None = None
    cv_signed_view_url: str | None = None
    file_ext: str | None = None
    cv_sha256: str | None = None
    is_readable: bool | None = None
    cv_quality_score: float | None = None
    cv_match_score: int | None = None
    sync_badge: str | None = None
    analyzed_at: datetime | None = None


class AdminCandidateListItem(BaseModel):
    profile_id: UUID
    user_id: UUID
    full_name: str
    email: str
    phone: str | None
    account_status: str
    is_verified: bool
    profile_status: str
    experience_mode: str
    current_city: str | None
    total_experience_months: int
    total_experience_label: str
    completeness_score: int
    has_cv: bool
    cv_quality_score: float | None
    cv_match_score: int | None
    profile_updated_at: datetime
    created_at: datetime


class AdminCandidateDetailResponse(BaseModel):
    profile_id: UUID
    user_id: UUID
    email: str
    phone: str | None
    account_status: str
    is_verified: bool

    profile_status: str
    experience_mode: str
    current_employment_status: str | None

    full_name: str
    current_city: str | None
    headline: str | None
    about_me: str | None
    date_of_birth: date | None

    latest_job_title: str | None = None
    latest_employer: str | None = None
    total_experience_months: int
    total_experience_label: str
    completeness_score: int
    missing_items: list[dict]

    cv_quality_score: float | None
    cv_match_score: int | None
    cv_filename: str | None
    cv_uploaded_at: datetime | None
    cv_signed_view_url: str | None
    cv_analysis: AdminCandidateCvSnapshot

    linkedin_url: str | None
    portfolio_github_url: str | None

    preferred_job_roles: list[str]
    preferred_industries: list[str]
    preferred_employment_types: list[str]
    work_mode: str | None
    preferred_work_locations: list[str]
    expected_annual_ctc_min: float | None
    expected_annual_ctc_max: float | None
    availability_type: str | None
    notice_period_days: int | None
    available_from_date: date | None

    experiences: list[dict]
    projects: list[dict]
    educations: list[dict]
    skills: list[dict]
    certifications: list[dict]

    recent_admin_actions: list[AdminCandidateActionLogItem] = []

    terms_accepted_at: datetime | None
    profile_updated_at: datetime
    created_at: datetime


class CandidateProfileModerationRequest(BaseModel):
    profile_status: Literal["ACTIVE", "DRAFT"]
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_reason_when_unpublishing(self) -> "CandidateProfileModerationRequest":
        if self.profile_status == "DRAFT" and not (self.reason and self.reason.strip()):
            raise ValueError(
                "Please provide a clear reason when moving a candidate profile back to Draft."
            )
        return self