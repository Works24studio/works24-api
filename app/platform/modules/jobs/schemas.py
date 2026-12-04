from datetime import date, datetime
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
    """Save as Draft: works even if required fields are incomplete."""
    client_company_id: UUID | None = None
    is_client_confidential: bool = False

    job_title: str = Field(default="Untitled Draft Job", min_length=1, max_length=255)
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


class JobPublishRequest(BaseModel):
    """Publish / Preview Job: validates all required (*) fields and salary/deadline rules."""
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
            raise ValueError(f"department must be one of {DEPARTMENTS}")
        return v

    @field_validator("workforce_track")
    @classmethod
    def check_track(cls, v: str) -> str:
        if v not in WORKFORCE_TRACKS:
            raise ValueError(f"workforce_track must be one of {WORKFORCE_TRACKS}")
        return v

    @field_validator("employment_type")
    @classmethod
    def check_emp_type(cls, v: str) -> str:
        if v not in JOB_EMPLOYMENT_TYPES:
            raise ValueError(f"employment_type must be one of {JOB_EMPLOYMENT_TYPES}")
        return v

    @field_validator("workplace_type")
    @classmethod
    def check_workplace(cls, v: str) -> str:
        if v not in WORKPLACE_TYPES:
            raise ValueError(f"workplace_type must be one of {WORKPLACE_TYPES}")
        return v

    @field_validator("experience_range")
    @classmethod
    def check_exp_range(cls, v: str) -> str:
        if v not in EXPERIENCE_RANGES:
            raise ValueError(f"experience_range must be one of {EXPERIENCE_RANGES}")
        return v

    @field_validator("max_notice_period")
    @classmethod
    def check_notice(cls, v: str | None) -> str | None:
        if v is not None and v not in MAX_NOTICE_PERIODS:
            raise ValueError(f"max_notice_period must be one of {MAX_NOTICE_PERIODS}")
        return v

    @field_validator("working_days")
    @classmethod
    def check_days(cls, v: str | None) -> str | None:
        if v is not None and v not in WORKING_DAYS_OPTIONS:
            raise ValueError(f"working_days must be one of {WORKING_DAYS_OPTIONS}")
        return v

    @field_validator("work_shift")
    @classmethod
    def check_shift(cls, v: str | None) -> str | None:
        if v is not None and v not in WORK_SHIFT_OPTIONS:
            raise ValueError(f"work_shift must be one of {WORK_SHIFT_OPTIONS}")
        return v

    @model_validator(mode="after")
    def check_job_rules(self) -> "JobPublishRequest":
        if self.workplace_type in ("ONSITE", "HYBRID") and not (self.job_location and self.job_location.strip()):
            raise ValueError("Job Location is required for Onsite and Hybrid roles.")

        if (
            self.salary_min_lpa is not None
            and self.salary_max_lpa is not None
            and self.salary_min_lpa > self.salary_max_lpa
        ):
            raise ValueError("Minimum salary (LPA) cannot exceed maximum salary (LPA).")

        if self.application_deadline and self.application_deadline < date.today():
            raise ValueError("Application deadline cannot be in the past.")

        return self


class JobLifecycleStatusRequest(BaseModel):
    status: Literal["PAUSED", "CLOSED"]


class JobAlertPreferenceRequest(BaseModel):
    is_enabled: bool = True
    frequency: Literal["DAILY", "WEEKLY"] = "DAILY"