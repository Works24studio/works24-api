from datetime import datetime
from uuid import UUID
from pydantic import BaseModel


class CvIntelligenceTelemetryResponse(BaseModel):
    total_analyzed_cvs: int
    unreadable_cv_count: int
    average_quality_score: float | None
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
    match_percentage: int | None
    header_badge: str | None
    analyzed_at: datetime


class AdminCvAnalysisDetailResponse(BaseModel):
    analysis_id: UUID
    profile_id: UUID
    user_id: UUID
    full_name: str
    email: str
    experience_mode: str
    cv_filename: str | None
    cv_sha256: str
    file_ext: str
    is_readable: bool
    cv_signed_view_url: str | None
    quality_score: float | None
    quality_report_json: dict
    match_percentage: int | None
    sync_report_json: dict
    parsed_cv_json: dict
    raw_text_preview: str | None
    analyzed_at: datetime