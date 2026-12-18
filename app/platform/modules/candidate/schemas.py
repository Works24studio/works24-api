from datetime import date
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
            raise ValueError(
                "Please choose a valid employment type (such as Full Time, Internship, or Contract)."
            )
        return v

    @model_validator(mode="after")
    def check_dates(self) -> "ExperienceItemSchema":
        if self.is_current:
            self.end_month = None
            self.end_year = None
        else:
            if self.end_month is None or self.end_year is None:
                raise ValueError(
                    "Please add an end month and year, or mark this role as currently active."
                )
            if (self.end_year, self.end_month) < (self.start_year, self.start_month):
                raise ValueError(
                    "End date shouldn't be earlier than the start date for this role."
                )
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

    @model_validator(mode="after")
    def reject_completely_empty_draft(self) -> "CandidateProfileDraftRequest":
        raw = self.model_dump(exclude_unset=True)
        has_any_value = False
        for val in raw.values():
            if isinstance(val, str) and val.strip():
                has_any_value = True
                break
            if isinstance(val, list) and len(val) > 0:
                has_any_value = True
                break
            if val is not None and not isinstance(val, (str, list)):
                has_any_value = True
                break
        if not has_any_value:
            raise ValueError(
                "Your draft is empty. Please enter at least one detail before saving."
            )
        return self


class CandidateProfileSubmitRequest(BaseModel):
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
            raise ValueError("Please choose a valid current status.")
        return v

    @field_validator("work_mode")
    @classmethod
    def check_work_mode(cls, v: str | None) -> str | None:
        if v is not None and v not in WORK_MODES:
            raise ValueError(
                "Please choose On-Site, Hybrid, or Remote for your work mode."
            )
        return v

    @field_validator("availability_type")
    @classmethod
    def check_availability(cls, v: str | None) -> str | None:
        if v is not None and v not in AVAILABILITY_TYPES:
            raise ValueError(
                "Please select how soon you can join or your notice period."
            )
        return v

    @model_validator(mode="after")
    def check_business_rules(self) -> "CandidateProfileSubmitRequest":
        if not self.accepted_terms_and_privacy:
            raise ValueError(
                "Please accept the Terms of Use and Privacy Policy to activate your profile."
            )

        if self.experience_mode == "EXPERIENCED" and len(self.experiences) < 1:
            raise ValueError(
                "Please add at least one work experience entry, or switch to Fresher mode."
            )

        if self.work_mode != "REMOTE" and len(self.preferred_work_locations) < 1:
            raise ValueError(
                "Please add at least one preferred city, or choose Remote work mode."
            )

        if (
            self.expected_annual_ctc_min is not None
            and self.expected_annual_ctc_max is not None
            and self.expected_annual_ctc_min > self.expected_annual_ctc_max
        ):
            raise ValueError(
                "Minimum expected pay shouldn't be higher than maximum expected pay."
            )

        return self


# ---------------------------------------------------------------------------
# Lenient Schemas for Instant ATS CV Download (works when ANY single stage is done)
# ---------------------------------------------------------------------------


class DownloadCvExperienceItem(BaseModel):
    company_name: str | None = Field(default=None, max_length=255)
    job_title: str | None = Field(default=None, max_length=255)
    start_month: int | None = None
    start_year: int | None = None
    end_month: int | None = None
    end_year: int | None = None
    is_current: bool = False
    description: str | None = Field(default=None, max_length=4000)


class DownloadCvProjectItem(BaseModel):
    project_name: str | None = Field(default=None, max_length=255)
    organisation_name: str | None = Field(default=None, max_length=255)
    start_month: int | None = None
    start_year: int | None = None
    end_month: int | None = None
    end_year: int | None = None
    is_ongoing: bool = False
    description: str | None = Field(default=None, max_length=3000)
    project_url: str | None = Field(default=None, max_length=500)


class DownloadCvEducationItem(BaseModel):
    qualification: str | None = Field(default=None, max_length=150)
    institution: str | None = Field(default=None, max_length=255)
    field_of_study: str | None = Field(default=None, max_length=150)
    graduation_year: int | None = None
    is_currently_studying: bool = False


class DownloadCvSkillItem(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    canonical_name: str | None = Field(default=None, max_length=120)
    is_pinned: bool = False


class DownloadCvCertificationItem(BaseModel):
    certification_name: str | None = Field(default=None, max_length=255)
    issuing_organisation: str | None = Field(default=None, max_length=255)
    issue_year: int | None = None
    credential_url: str | None = Field(default=None, max_length=500)


class CandidateProfileDownloadCvRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=255)
    current_city: str | None = Field(default=None, max_length=120)
    headline: str | None = Field(default=None, max_length=255)
    about_me: str | None = Field(default=None, max_length=4000)
    linkedin_url: str | None = Field(default=None, max_length=500)
    portfolio_github_url: str | None = Field(default=None, max_length=500)

    experiences: list[DownloadCvExperienceItem] | None = None
    projects: list[DownloadCvProjectItem] | None = None
    educations: list[DownloadCvEducationItem] | None = None
    skills: list[DownloadCvSkillItem] | None = None
    certifications: list[DownloadCvCertificationItem] | None = None