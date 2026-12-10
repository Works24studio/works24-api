from pydantic import BaseModel, Field


class AiFeatureBreakdownItem(BaseModel):
    feature: str
    total_runs: int
    estimated_tokens: int
    estimated_cost_inr: float
    status: str


class AiUsageSummaryResponse(BaseModel):
    total_candidate_profiles: int
    resumes_uploaded_count: int
    resumes_parsed_count: int
    resumes_unreadable_count: int
    total_ai_match_evaluations: int
    strong_matches_count: int
    moderate_matches_count: int
    average_ai_match_score: float
    average_cv_quality_score: float
    estimated_total_tokens: int
    estimated_total_cost_inr: float
    feature_breakdown: list[AiFeatureBreakdownItem]


class PlatformSettingsPayload(BaseModel):
    auto_approve_verified_employer_jobs: bool = False
    min_ai_match_badge_score: int = Field(default=70, ge=0, le=100)
    support_sla_hours: int = Field(default=24, ge=1, le=168)
    max_cv_upload_mb: int = Field(default=5, ge=1, le=25)
    candidate_registration_open: bool = True
    employer_registration_open: bool = True
    require_work_email_otp: bool = True
    maintenance_banner_message: str = Field(default="", max_length=300)