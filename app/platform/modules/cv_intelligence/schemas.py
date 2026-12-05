from datetime import datetime
from typing import Literal
from uuid import UUID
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


class PulseCheckItem(BaseModel):
    check_id: str
    label: str
    score: float
    max_score: float
    status: Literal["PASS", "WARNING", "CRITICAL"]
    finding: str
    recommendation: str | None = None


class PulsePillarItem(BaseModel):
    pillar_id: str
    title: str
    score: float
    max_score: float
    percentage: int
    checks: list[PulseCheckItem] = []


class BulletRewriteItem(BaseModel):
    original_bullet: str
    improved_bullet: str
    reason: str


class CvQualityScoreResponse(BaseModel):
    has_cv: bool
    cv_filename: str | None = None
    cv_sha256: str | None = None
    cached_hit: bool = False
    quality_score: float | None = None
    overall_score_100: int = 0
    display_score: str | None = None
    max_score: float = 10.0
    ats_parse_rate: int = 0
    detected_persona: str = "MID_LEVEL_IC"
    peer_benchmark: str | None = None
    tailored_for_job_title: str | None = None
    is_readable: bool = True
    headline_feedback: str
    breakdown: CvQualityBreakdown | None = None
    pillars: list[PulsePillarItem] = []
    bullet_rewrites: list[BulletRewriteItem] = []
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