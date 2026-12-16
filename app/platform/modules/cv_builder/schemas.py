from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_opt_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _clean_str_list(values: list[str] | None) -> list[str]:
    if not values:
        return []
    return [item.strip() for item in values if isinstance(item, str) and item.strip()]


class CvHeaderSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    full_name: str | None = Field(default=None, max_length=120)
    headline: str | None = Field(default=None, max_length=180)
    location: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=150)
    linkedin_url: str | None = Field(default=None, max_length=300)
    portfolio_url: str | None = Field(default=None, max_length=300)

    @field_validator(
        "full_name",
        "headline",
        "location",
        "phone",
        "email",
        "linkedin_url",
        "portfolio_url",
        mode="before",
    )
    @classmethod
    def normalize_strings(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)


class CvExperienceItemSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    job_title: str | None = Field(default=None, max_length=150)
    company: str | None = Field(default=None, max_length=150)
    location: str | None = Field(default=None, max_length=120)
    start_date: str | None = Field(default=None, max_length=40)
    end_date: str | None = Field(default=None, max_length=40)
    is_current: bool = False
    bullets: list[str] = Field(default_factory=list, max_length=15)

    @field_validator(
        "job_title", "company", "location", "start_date", "end_date", mode="before"
    )
    @classmethod
    def normalize_strings(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)

    @field_validator("bullets", mode="before")
    @classmethod
    def normalize_bullets(cls, v: list[str] | None) -> list[str]:
        return _clean_str_list(v)


class CvEducationItemSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    degree: str | None = Field(default=None, max_length=150)
    institution: str | None = Field(default=None, max_length=200)
    field_of_study: str | None = Field(default=None, max_length=150)
    graduation_year: str | None = Field(default=None, max_length=30)
    grade: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=120)

    @field_validator(
        "degree",
        "institution",
        "field_of_study",
        "graduation_year",
        "grade",
        "location",
        mode="before",
    )
    @classmethod
    def normalize_strings(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)


class CvProjectItemSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(default=None, max_length=150)
    role_or_tech: str | None = Field(default=None, max_length=180)
    date_range: str | None = Field(default=None, max_length=60)
    url: str | None = Field(default=None, max_length=300)
    bullets: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("name", "role_or_tech", "date_range", "url", mode="before")
    @classmethod
    def normalize_strings(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)

    @field_validator("bullets", mode="before")
    @classmethod
    def normalize_bullets(cls, v: list[str] | None) -> list[str]:
        return _clean_str_list(v)


class CvCertificationItemSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(default=None, max_length=180)
    issuer: str | None = Field(default=None, max_length=180)
    year: str | None = Field(default=None, max_length=30)
    credential_url: str | None = Field(default=None, max_length=300)

    @field_validator("name", "issuer", "year", "credential_url", mode="before")
    @classmethod
    def normalize_strings(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)


class CvCustomSectionSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = Field(default=None, max_length=100)
    items: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)

    @field_validator("items", mode="before")
    @classmethod
    def normalize_items(cls, v: list[str] | None) -> list[str]:
        return _clean_str_list(v)


class CvBuilderDocumentSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    header: CvHeaderSchema = Field(default_factory=CvHeaderSchema)
    summary: str | None = Field(default=None, max_length=2000)
    experiences: list[CvExperienceItemSchema] = Field(default_factory=list, max_length=20)
    educations: list[CvEducationItemSchema] = Field(default_factory=list, max_length=10)
    skills: list[str] = Field(default_factory=list, max_length=80)
    projects: list[CvProjectItemSchema] = Field(default_factory=list, max_length=15)
    certifications: list[CvCertificationItemSchema] = Field(default_factory=list, max_length=15)
    custom_sections: list[CvCustomSectionSchema] = Field(default_factory=list, max_length=5)

    @field_validator("summary", mode="before")
    @classmethod
    def normalize_summary(cls, v: str | None) -> str | None:
        return _clean_opt_str(v)

    @field_validator("skills", mode="before")
    @classmethod
    def normalize_skills(cls, v: list[str] | None) -> list[str]:
        return _clean_str_list(v)


class CvBuilderStateResponse(BaseModel):
    draft: CvBuilderDocumentSchema
    pdf_generations_used: int
    max_free_generations: int
    remaining_generations: int
    is_limit_reached: bool
    last_generated_at: datetime | None = None


class CvBuilderDraftSaveResponse(BaseModel):
    message: str
    updated_at: datetime