from typing import Literal
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, Field


class QualityDimensionScore(BaseModel):
    score: float
    max: float
    status: str | None = None


class CvQualityBreakdown(BaseModel):
    completeness: QualityDimensionScore
    clarity_and_structure: QualityDimensionScore
    examples_and_achievements: QualityDimensionScore
    consistent_dates_and_details: QualityDimensionScore


class CvQualityScoreResponse(BaseModel):
    has_cv: bool
    cv_filename: str | None = None
    cv_sha256: str | None = None
    cached_hit: bool = False
    quality_score: float | None = None
    display_score: str | None = None
    max_score: float = 10.0
    is_readable: bool = True
    headline_feedback: str
    breakdown: CvQualityBreakdown | None = None
    improvement_tips: list[str] = []
    strengths: list[str] = []
    analyzed_at: datetime | None = None

class ExperienceDecisionItem(BaseModel):
    action: Literal["USE_CV", "KEEP_PROFILE", "ADD_FROM_CV"]
    profile_experience_id: UUID | None = None
    cv_index: int | None = None


class EducationDecisionItem(BaseModel):
    action: Literal["USE_CV", "KEEP_PROFILE", "ADD_FROM_CV"]
    profile_education_id: UUID | None = None
    cv_index: int | None = None


class CvSyncApplyRequest(BaseModel):
    accept_all_cv_updates: bool = Field(
        default=False,
        description="Applies all CONFLICT (CV version) and NEW_IN_CV updates while preserving MISSING_IN_CV records.",
    )
    use_cv_full_name: bool = False
    add_skills: list[str] = Field(default_factory=list)
    experience_decisions: list[ExperienceDecisionItem] = Field(default_factory=list)
    education_decisions: list[EducationDecisionItem] = Field(default_factory=list)