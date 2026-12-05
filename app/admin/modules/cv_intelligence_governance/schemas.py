from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field


class CvIntelligenceTelemetryResponse(BaseModel):
    total_analyzed_cvs: int
    unreadable_cv_count: int
    average_quality_score: float | None
    average_pulse_score_100: int | None = None
    average_match_percentage: float | None
    total_sync_commits_logged: int


class AdminCvAnalysisListItem(BaseModel):
    analysis_id: UUID
    profile_id: UUID
    user_id: UUID
    full_name: str
    email: str
    experience_mode: str
    cv_filename: str | None
    file_ext: str
    cv_sha256: str
    is_readable: bool
    quality_score: float | None
    overall_score_100: int | None = None
    ats_parse_rate: int | None = None
    detected_persona: str | None = None
    match_percentage: int | None
    header_badge: str | None
    analyzed_at: datetime


class AdminFormattedCvData(BaseModel):
    detected_name: str | None = None
    detected_headline: str | None = None
    detected_city: str | None = None
    emails: list[str] = []
    phones: list[str] = []
    linkedin_urls: list[str] = []
    portfolio_urls: list[str] = []
    word_count: int = 0
    page_count: int = 1
    ats_parse_rate: int = 0
    sections_present: dict[str, bool] = {}
    experiences: list[dict] = []
    educations: list[dict] = []
    extracted_skills: list[str] = []
    quantified_metrics: list[str] = []
    detected_soft_skills: list[str] = []
    leadership_hits: list[str] = []
    bias_triggers: list[str] = []
    typos_found: list[str] = []


class AdminCvAnalysisDetailResponse(BaseModel):
    analysis_id: UUID
    profile_id: UUID
    user_id: UUID
    full_name: str
    email: str
    phone: str | None = None
    experience_mode: str
    cv_filename: str | None
    cv_sha256: str
    file_ext: str
    is_readable: bool
    cv_signed_view_url: str | None
    quality_score: float | None
    overall_score_100: int | None = None
    ats_parse_rate: int | None = None
    detected_persona: str | None = None
    peer_benchmark: str | None = None
    headline_feedback: str | None = None
    formatted_cv: AdminFormattedCvData
    pillars: list[dict] = []
    bullet_rewrites: list[dict] = []
    quality_report_json: dict
    match_percentage: int | None
    sync_report_json: dict
    parsed_cv_json: dict
    raw_text_preview: str | None
    analyzed_at: datetime


class AdminCvFlagRequest(BaseModel):
    is_readable: bool
    admin_note: str = Field(..., min_length=5, max_length=500)


class AdminBulkReanalyzeRequest(BaseModel):
    profile_ids: list[UUID] = Field(..., min_length=1, max_length=25)