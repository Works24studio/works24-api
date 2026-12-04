from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, field_validator, model_validator

from app.platform.modules.candidate.constants import (
    AVAILABILITY_TYPES,
    CURRENT_EMPLOYMENT_STATUSES,
    EMPLOYMENT_TYPES,
    WORK_MODES,
)


class ExperienceItemSchema(BaseModel):
    id: UUID | None = None
    company_name: str = Field(..., min_length=1, max_length=255)
    job_title: str = Field(..., min_length=1, max_length=255)
    employment_type: str = Field(default="FULL_TIME")
    start_month: int = Field(..., ge=1, le=12)
    start_year: int = Field(..., ge=1960, le=2035)
    end_month: int | None = Field(default=None, ge=1, le=12)
    end_year: int | None = Field(default=None, ge=1960, le=2035)
    is_current: bool = False
    description: str | None = Field(default=None, max_length=4000)
    salary_amount: Decimal | None = Field(default=None, ge=0)
    salary_frequency: Literal["PER_MONTH", "PER_YEAR"] | None = None

    @field_validator("employment_type")
    @classmethod
    def check_emp_type(cls, v: str) -> str:
        if v not in EMPLOYMENT_TYPES:
            raise ValueError(f"employment_type must be one of {EMPLOYMENT_TYPES}")
        return v

    @model_validator(mode="after")
    def check_dates(self) -> "ExperienceItemSchema":
        if self.is_current:
            self.end_month = None
            self.end_year = None
        else:
            if self.end_month is None or self.end_year is None:
                raise ValueError("End month and year are required unless 'I currently work here' is selected.")
            if (self.end_year, self.end_month) < (self.start_year, self.start_month):
                raise ValueError("End date cannot be earlier than start date.")
        return self


class ProjectItemSchema(BaseModel):
    id: UUID | None = None
    project_name: str = Field(..., min_length=1, max_length=255)
    organisation_name: str | None = Field(default=None, max_length=255)
    start_month: int | None = Field(default=None, ge=1, le=12)
    start_year: int | None = Field(default=None, ge=1960, le=2035)
    end_month: int | None = Field(default=None, ge=1, le=12)
    end_year: int | None = Field(default=None, ge=1960, le=2035)
    is_ongoing: bool = False
    description: str | None = Field(default=None, max_length=3000)
    project_url: str | None = Field(default=None, max_length=500)


class EducationItemSchema(BaseModel):
    id: UUID | None = None
    qualification: str = Field(..., min_length=1, max_length=150)
    institution: str = Field(..., min_length=1, max_length=255)
    field_of_study: str | None = Field(default=None, max_length=150)
    graduation_year: int = Field(..., ge=1960, le=2035)
    is_currently_studying: bool = False


class SkillItemSchema(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    is_pinned: bool = False


class CertificationItemSchema(BaseModel):
    id: UUID | None = None
    certification_name: str = Field(..., min_length=1, max_length=255)
    issuing_organisation: str | None = Field(default=None, max_length=255)
    issue_year: int | None = Field(default=None, ge=1960, le=2035)
    credential_url: str | None = Field(default=None, max_length=500)


class CandidateProfileDraftRequest(BaseModel):
    """Save as Draft: works even if required fields are blank."""
    experience_mode: Literal["FRESHER", "EXPERIENCED"] | None = None
    current_employment_status: str | None = None

    full_name: str | None = Field(default=None, max_length=255)
    current_city: str | None = Field(default=None, max_length=120)
    headline: str | None = Field(default=None, max_length=255)
    about_me: str | None = Field(default=None, max_length=4000)
    date_of_birth: date | None = None

    experiences: list[ExperienceItemSchema] | None = None
    projects: list[ProjectItemSchema] | None = None
    educations: list[EducationItemSchema] | None = None
    skills: list[SkillItemSchema] | None = None
    certifications: list[CertificationItemSchema] | None = None

    preferred_job_roles: list[str] | None = None
    preferred_industries: list[str] | None = None
    preferred_employment_types: list[str] | None = None
    work_mode: str | None = None
    preferred_work_locations: list[str] | None = None
    expected_annual_ctc_min: Decimal | None = Field(default=None, ge=0)
    expected_annual_ctc_max: Decimal | None = Field(default=None, ge=0)
    availability_type: str | None = None
    notice_period_days: int | None = Field(default=None, ge=0, le=365)
    available_from_date: date | None = None

    linkedin_url: str | None = Field(default=None, max_length=500)
    portfolio_github_url: str | None = Field(default=None, max_length=500)


class CandidateProfileSubmitRequest(BaseModel):
    """Create Profile / Save Profile: enforces all required (*) fields."""
    experience_mode: Literal["FRESHER", "EXPERIENCED"]
    current_employment_status: str | None = None

    full_name: str = Field(..., min_length=2, max_length=255)
    current_city: str = Field(..., min_length=2, max_length=120)
    headline: str | None = Field(default=None, max_length=255)
    about_me: str | None = Field(default=None, max_length=4000)
    date_of_birth: date | None = None

    experiences: list[ExperienceItemSchema] = Field(default_factory=list)
    projects: list[ProjectItemSchema] = Field(default_factory=list)
    educations: list[EducationItemSchema] = Field(..., min_length=1)
    skills: list[SkillItemSchema] = Field(..., min_length=1)
    certifications: list[CertificationItemSchema] = Field(default_factory=list)

    preferred_job_roles: list[str] = Field(..., min_length=1)
    preferred_industries: list[str] = Field(default_factory=list)
    preferred_employment_types: list[str] = Field(default_factory=list)
    work_mode: str | None = None
    preferred_work_locations: list[str] = Field(default_factory=list)
    expected_annual_ctc_min: Decimal | None = Field(default=None, ge=0)
    expected_annual_ctc_max: Decimal | None = Field(default=None, ge=0)
    availability_type: str | None = None
    notice_period_days: int | None = Field(default=None, ge=0, le=365)
    available_from_date: date | None = None

    linkedin_url: str | None = Field(default=None, max_length=500)
    portfolio_github_url: str | None = Field(default=None, max_length=500)
    accepted_terms_and_privacy: bool = True

    @field_validator("current_employment_status")
    @classmethod
    def check_emp_status(cls, v: str | None) -> str | None:
        if v is not None and v not in CURRENT_EMPLOYMENT_STATUSES:
            raise ValueError(f"current_employment_status must be one of {CURRENT_EMPLOYMENT_STATUSES}")
        return v

    @field_validator("work_mode")
    @classmethod
    def check_work_mode(cls, v: str | None) -> str | None:
        if v is not None and v not in WORK_MODES:
            raise ValueError(f"work_mode must be one of {WORK_MODES}")
        return v

    @field_validator("availability_type")
    @classmethod
    def check_availability(cls, v: str | None) -> str | None:
        if v is not None and v not in AVAILABILITY_TYPES:
            raise ValueError(f"availability_type must be one of {AVAILABILITY_TYPES}")
        return v

    @model_validator(mode="after")
    def check_business_rules(self) -> "CandidateProfileSubmitRequest":
        if not self.accepted_terms_and_privacy:
            raise ValueError("You must accept the Terms of Use and Privacy Policy.")

        if self.experience_mode == "EXPERIENCED" and len(self.experiences) < 1:
            raise ValueError("Experienced candidates must add at least one work experience entry.")

        if self.work_mode != "REMOTE" and len(self.preferred_work_locations) < 1:
            raise ValueError("Preferred Work Locations is required unless Work Mode is set to Remote.")

        if (
            self.expected_annual_ctc_min is not None
            and self.expected_annual_ctc_max is not None
            and self.expected_annual_ctc_min > self.expected_annual_ctc_max
        ):
            raise ValueError("Minimum expected annual pay cannot exceed maximum expected annual pay.")

        return self