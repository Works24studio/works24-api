from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator


class SaveJobRequest(BaseModel):
    personal_note: str | None = Field(default=None, max_length=255)


class JobAlertCreateRequest(BaseModel):
    alert_name: str = Field(..., min_length=2, max_length=100)
    keywords: list[str] = Field(default_factory=list, max_length=10)
    skills: list[str] = Field(default_factory=list, max_length=15)
    preferred_cities: list[str] = Field(default_factory=list, max_length=10)
    work_modes: list[Literal["REMOTE", "HYBRID", "ONSITE"]] = Field(default_factory=list)
    employment_types: list[Literal["FULL_TIME", "PART_TIME", "CONTRACT", "INTERNSHIP"]] = Field(default_factory=list)
    min_ctc_lpa: float | None = Field(default=None, ge=0, le=500)
    min_experience_years: float | None = Field(default=None, ge=0, le=50)
    max_experience_years: float | None = Field(default=None, ge=0, le=50)
    frequency: Literal["DAILY", "WEEKLY", "PAUSED"] = "DAILY"

    @field_validator("keywords", "skills", "preferred_cities")
    @classmethod
    def clean_str_lists(cls, items: list[str]) -> list[str]:
        seen = set()
        cleaned = []
        for raw in items:
            val = raw.strip()
            if val and val.lower() not in seen:
                seen.add(val.lower())
                cleaned.append(val)
        return cleaned

    @model_validator(mode="after")
    def validate_exp_bounds(self) -> "JobAlertCreateRequest":
        if (
            self.min_experience_years is not None
            and self.max_experience_years is not None
            and self.min_experience_years > self.max_experience_years
        ):
            raise ValueError("Minimum experience years shouldn't exceed maximum experience years.")
        return self


class JobAlertUpdateRequest(BaseModel):
    alert_name: str | None = Field(default=None, min_length=2, max_length=100)
    keywords: list[str] | None = Field(default=None, max_length=10)
    skills: list[str] | None = Field(default=None, max_length=15)
    preferred_cities: list[str] | None = Field(default=None, max_length=10)
    work_modes: list[Literal["REMOTE", "HYBRID", "ONSITE"]] | None = None
    employment_types: list[Literal["FULL_TIME", "PART_TIME", "CONTRACT", "INTERNSHIP"]] | None = None
    min_ctc_lpa: float | None = Field(default=None, ge=0, le=500)
    min_experience_years: float | None = Field(default=None, ge=0, le=50)
    max_experience_years: float | None = Field(default=None, ge=0, le=50)
    frequency: Literal["DAILY", "WEEKLY", "PAUSED"] | None = None
    is_active: bool | None = None


class CandidateVisibilityUpdateRequest(BaseModel):
    visibility_mode: Literal["ACTIVE_LOOKING", "OPEN_TO_OFFERS", "HIDDEN"] = "ACTIVE_LOOKING"
    blocked_company_domains: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Company email/website domains hidden from seeing your profile (e.g., ['tcs.com', 'infosys.com']).",
    )
    daily_ai_digest_enabled: bool = True
    application_status_emails_enabled: bool = True

    @field_validator("blocked_company_domains")
    @classmethod
    def normalize_domains(cls, domains: list[str]) -> list[str]:
        cleaned = []
        seen = set()
        for raw in domains:
            d = (
                raw.strip()
                .lower()
                .removeprefix("https://")
                .removeprefix("http://")
                .removeprefix("www.")
                .split("/")[0]
            )
            if "@" in d:
                d = d.split("@", 1)[1]
            if d and "." in d and d not in seen:
                seen.add(d)
                cleaned.append(d)
        return cleaned