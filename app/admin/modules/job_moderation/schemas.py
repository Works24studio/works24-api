from datetime import date, datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class JobAtsPipelineSnapshot(BaseModel):
    total_applications: int = 0
    applied_count: int = 0
    viewed_count: int = 0
    shortlisted_count: int = 0
    interview_scheduled_count: int = 0
    offered_count: int = 0
    hired_count: int = 0
    rejected_count: int = 0
    withdrawn_count: int = 0
    average_ai_match_score: float | None = None


class AdminJobTelemetryResponse(BaseModel):
    pending_review_count: int
    published_live_count: int
    draft_count: int
    rejected_count: int
    paused_or_closed_count: int
    suspended_count: int


class AdminJobListItem(BaseModel):
    job_id: UUID
    slug: str
    job_title: str
    status: str
    hiring_account_type: str
    company_id: UUID
    company_name: str
    company_verification_status: str
    client_company_name: str | None
    is_client_confidential: bool
    department: str | None
    workplace_type: str | None
    job_location: str | None
    experience_range: str | None
    salary_min_lpa: float | None
    salary_max_lpa: float | None
    application_deadline: date | None
    views_count: int
    applications_count: int
    ats_summary: JobAtsPipelineSnapshot | None = None
    created_at: datetime
    updated_at: datetime


class AdminJobDetailResponse(AdminJobListItem):
    workforce_track: str | None
    number_of_openings: int
    employment_type: str | None
    remote_location_restriction: str | None
    job_description: str | None
    target_skills: list[str]
    educational_qualification: str | None
    max_notice_period: str | None
    required_languages: list[str]
    industry_experience: list[str]
    travel_required: bool
    working_days: str | None
    work_shift: str | None
    benefits_and_perks: list[str]
    moderation_notes: str | None
    reviewed_by_admin_id: UUID | None
    reviewed_at: datetime | None
    published_at: datetime | None
    posted_by_email: str | None
    ats_pipeline: JobAtsPipelineSnapshot


class AdminJobModerationDecisionRequest(BaseModel):
    decision: Literal["APPROVE_AND_ACTIVATE", "REJECT", "SUSPEND", "CLOSE", "REOPEN_REVIEW"]
    moderation_notes: str | None = Field(
        default=None,
        max_length=2000,
        description="Required when rejecting, suspending, or closing a job listing.",
    )

    @model_validator(mode="after")
    def validate_notes_on_negative_action(self) -> "AdminJobModerationDecisionRequest":
        if self.decision in ("REJECT", "SUSPEND", "CLOSE") and not (
            self.moderation_notes and len(self.moderation_notes.strip()) >= 10
        ):
            raise ValueError(
                "Please share a clear reason (at least 10 characters) when rejecting, suspending, or closing a job."
            )
        return self