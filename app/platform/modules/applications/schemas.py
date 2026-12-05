from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class JobApplyRequest(BaseModel):
    cover_note: str | None = Field(default=None, max_length=2000)
    expected_ctc_lpa: Decimal | None = Field(default=None, ge=0)
    notice_period_days: int | None = Field(default=None, ge=0, le=365)


class InterviewDetailsPayload(BaseModel):
    scheduled_for: str = Field(..., min_length=4, max_length=120, description="e.g., 2026-12-10 11:30 AM IST")
    mode: Literal["VIDEO", "ONSITE", "PHONE"] = "VIDEO"
    meeting_link_or_address: str = Field(..., min_length=4, max_length=500)
    interviewer_name: str | None = Field(default=None, max_length=150)


class AtsStageTransitionRequest(BaseModel):
    new_status: Literal[
        "VIEWED",
        "SHORTLISTED",
        "INTERVIEW_SCHEDULED",
        "OFFERED",
        "HIRED",
        "REJECTED",
    ]
    interview_details: InterviewDetailsPayload | None = None
    candidate_visible_note: str | None = Field(default=None, max_length=500)
    rejection_reason: str | None = Field(default=None, max_length=255)
    recruiter_internal_notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_stage_requirements(self) -> "AtsStageTransitionRequest":
        if self.new_status == "INTERVIEW_SCHEDULED" and self.interview_details is None:
            raise ValueError("Please add interview date/time, mode, and meeting link or venue when scheduling an interview.")
        if self.new_status == "REJECTED" and not (self.rejection_reason and self.rejection_reason.strip()):
            raise ValueError("Please add a brief rejection reason for your hiring records.")
        return self