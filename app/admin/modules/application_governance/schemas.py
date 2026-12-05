from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class AdminApplicationTelemetryResponse(BaseModel):
    total_applications: int
    applied_count: int
    viewed_count: int
    shortlisted_count: int
    interview_scheduled_count: int
    offered_count: int
    hired_count: int
    rejected_count: int
    withdrawn_count: int
    average_ai_match_score: float | None


class AdminApplicationListItem(BaseModel):
    application_id: UUID
    status: str
    ai_match_score: int
    job_id: UUID
    job_title: str
    company_id: UUID
    company_name: str
    hiring_account_type: str | None = None
    client_company_name: str | None = None
    is_client_confidential: bool
    candidate_profile_id: UUID
    candidate_name: str
    candidate_email: str
    candidate_phone: str | None = None
    applied_at: datetime
    updated_at: datetime


class AdminApplicationDetailResponse(AdminApplicationListItem):
    ai_match_summary: str | None
    skill_gap_snapshot: dict
    cover_note: str | None
    expected_ctc_lpa: float | None
    notice_period_days: int | None
    cv_filename_snapshot: str | None
    cv_signed_download_url: str | None
    viewed_at: datetime | None
    shortlisted_at: datetime | None
    interview_scheduled_at: datetime | None
    interview_details: dict | None
    rejection_reason: str | None
    recruiter_internal_notes: str | None
    timeline: list[dict]


class AdminApplicationOverrideRequest(BaseModel):
    action: Literal["FORCE_REJECT", "REOPEN_TO_APPLIED"]
    reason: str = Field(..., min_length=10, max_length=500)

    @model_validator(mode="after")
    def clean_reason(self) -> "AdminApplicationOverrideRequest":
        self.reason = self.reason.strip()
        return self