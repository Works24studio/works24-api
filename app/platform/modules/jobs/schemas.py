from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, field_validator, model_validator

from app.platform.modules.jobs.constants import (
    DEPARTMENTS,
    EXPERIENCE_RANGES,
    JOB_EMPLOYMENT_TYPES,
    MAX_NOTICE_PERIODS,
    WORK_SHIFT_OPTIONS,
    WORKFORCE_TRACKS,
    WORKING_DAYS_OPTIONS,
    WORKPLACE_TYPES,
)


class ClientCompanyCreateRequest(BaseModel):
    client_name: str = Field(..., min_length=2, max_length=255)
    client_industry: str | None = Field(default=None, max_length=120)
    client_city: str | None = Field(default=None, max_length=120)
    client_website: str | None = Field(default=None, max_length=500)


class JobDraftRequest(BaseModel):
    client_company_id: UUID | None = None
    is_client_confidential: bool = False

    job_title: str | None = Field(default=None, max_length=255)
    department: str | None = None
    workforce_track: str | None = None
    number_of_openings: int = Field(default=1, ge=1, le=5000)
    employment_type: str | None = None
    workplace_type: str | None = None
    job_location: str | None = Field(default=None, max_length=150)
    remote_location_restriction: str | None = Field(default=None, max_length=255)
    application_deadline: date | None = None
    job_description: str | None = Field(default=None, max_length=15000)

    experience_range: str | None = None
    target_skills: list[str] = Field(default_factory=list)
    educational_qualification: str | None = Field(default=None, max_length=150)
    max_notice_period: str | None = None
    required_languages: list[str] = Field(default_factory=list)
    industry_experience: list[str] = Field(default_factory=list)
    travel_required: bool = False

    salary_min_lpa: Decimal | None = Field(default=None, ge=0)
    salary_max_lpa: Decimal | None = Field(default=None, ge=0)
    working_days: str | None = None
    work_shift: str | None = None
    benefits_and_perks: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def reject_empty_job_draft(self) -> "JobDraftRequest":
        has_text = any(
            isinstance(v, str) and v.strip()
            for v in (
                self.job_title,
                self.department,
                self.workforce_track,
                self.employment_type,
                self.workplace_type,
                self.job_location,
                self.job_description,
                self.experience_range,
                self.educational_qualification,
            )
        )
        has_lists = bool(self.target_skills or self.required_languages or self.industry_experience or self.benefits_and_perks)
        has_numbers = self.salary_min_lpa is not None or self.salary_max_lpa is not None or self.application_deadline is not None
        if not (has_text or has_lists or has_numbers):
            raise ValueError("Your job draft is empty. Please enter at least a job title, role details, or description before saving.")
        if not (self.job_title and self.job_title.strip()):
            self.job_title = "Untitled Draft Role"
        return self


class JobPublishRequest(BaseModel):
    client_company_id: UUID | None = None
    is_client_confidential: bool = False

    job_title: str = Field(..., min_length=2, max_length=255)
    department: str
    workforce_track: str
    number_of_openings: int = Field(..., ge=1, le=5000)
    employment_type: str
    workplace_type: str
    job_location: str | None = Field(default=None, max_length=150)
    remote_location_restriction: str | None = Field(default=None, max_length=255)
    application_deadline: date | None = None
    job_description: str = Field(..., min_length=20, max_length=15000)

    experience_range: str
    target_skills: list[str] = Field(default_factory=list)
    educational_qualification: str | None = Field(default=None, max_length=150)
    max_notice_period: str | None = Field(default="ANY")
    required_languages: list[str] = Field(default_factory=list)
    industry_experience: list[str] = Field(default_factory=list)
    travel_required: bool = False

    salary_min_lpa: Decimal | None = Field(default=None, ge=0)
    salary_max_lpa: Decimal | None = Field(default=None, ge=0)
    working_days: str | None = None
    work_shift: str | None = None
    benefits_and_perks: list[str] = Field(default_factory=list)

    @field_validator("department")
    @classmethod
    def check_dept(cls, v: str) -> str:
        if v not in DEPARTMENTS:
            raise ValueError("Please select a valid department from the dropdown.")
        return v

    @field_validator("workforce_track")
    @classmethod
    def check_track(cls, v: str) -> str:
        if v not in WORKFORCE_TRACKS:
            raise ValueError("Please select a valid discipline track.")
        return v

    @field_validator("employment_type")
    @classmethod
    def check_emp_type(cls, v: str) -> str:
        if v not in JOB_EMPLOYMENT_TYPES:
            raise ValueError("Please choose Full-time, Part-time, Contract, or Internship.")
        return v

    @field_validator("workplace_type")
    @classmethod
    def check_workplace(cls, v: str) -> str:
        if v not in WORKPLACE_TYPES:
            raise ValueError("Please choose Onsite, Hybrid, or Remote.")
        return v

    @field_validator("experience_range")
    @classmethod
    def check_exp_range(cls, v: str) -> str:
        if v not in EXPERIENCE_RANGES:
            raise ValueError("Please select a valid experience range preset.")
        return v

    @field_validator("max_notice_period")
    @classmethod
    def check_notice(cls, v: str | None) -> str | None:
        if v is not None and v not in MAX_NOTICE_PERIODS:
            raise ValueError("Please choose a valid maximum notice period.")
        return v

    @field_validator("working_days")
    @classmethod
    def check_days(cls, v: str | None) -> str | None:
        if v is not None and v not in WORKING_DAYS_OPTIONS:
            raise ValueError("Please select a valid working days schedule.")
        return v

    @field_validator("work_shift")
    @classmethod
    def check_shift(cls, v: str | None) -> str | None:
        if v is not None and v not in WORK_SHIFT_OPTIONS:
            raise ValueError("Please select Day, Night, or Rotational shift.")
        return v

    @model_validator(mode="after")
    def check_job_rules(self) -> "JobPublishRequest":
        if self.workplace_type in ("ONSITE", "HYBRID") and not (self.job_location and self.job_location.strip()):
            raise ValueError("Please enter a job city or location for Onsite and Hybrid roles.")

        if (
            self.salary_min_lpa is not None
            and self.salary_max_lpa is not None
            and self.salary_min_lpa > self.salary_max_lpa
        ):
            raise ValueError("Minimum annual pay (LPA) shouldn't exceed maximum annual pay (LPA).")

        if self.application_deadline and self.application_deadline < date.today():
            raise ValueError("Please pick an application deadline that is today or in the future.")

        return self


class JobLifecycleStatusRequest(BaseModel):
    status: Literal["PAUSED", "PUBLISHED", "CLOSED"]


class JobAlertPreferenceRequest(BaseModel):
    is_enabled: bool = True
    frequency: Literal["DAILY", "WEEKLY"] = "DAILY"