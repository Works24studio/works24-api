from datetime import date
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel

PlatformReportType = Literal[
    # Employer — Essential
    "EMPLOYER_JOB_POSTING",
    "EMPLOYER_JOBS_SUMMARY",          # Job Performance Report
    "EMPLOYER_CANDIDATE_REPORT",
    "EMPLOYER_APPLICANTS_PIPELINE",   # Application Status Report
    "EMPLOYER_INTERVIEW_REPORT",
    "EMPLOYER_HIRING_REPORT",
    "EMPLOYER_SUBSCRIPTION_USAGE",
    "EMPLOYER_PAYMENT_INVOICE",
    # Employer — Advanced
    "EMPLOYER_AI_MATCH_REPORT",
    "EMPLOYER_RECRUITMENT_PERFORMANCE",
    "EMPLOYER_TEAM_PERFORMANCE",
    "EMPLOYER_RESUME_DOWNLOAD",
    # Candidate
    "CANDIDATE_APPLICATIONS_HISTORY",
    "CANDIDATE_PROFILE_READINESS",
]

DatePresetType = Literal[
    "ALL",
    "TODAY",
    "LAST_7_DAYS",
    "LAST_30_DAYS",
    "THIS_MONTH",
    "CUSTOM",
]


class ReportGenerateRequest(BaseModel):
    report_type: PlatformReportType
    format: Literal["xlsx", "pdf", "csv"] = "xlsx"
    company_id: UUID | None = None
    job_id: UUID | None = None
    department: str | None = None
    location: str | None = None
    job_status: str | None = None
    recruiter_id: UUID | None = None
    date_preset: DatePresetType = "ALL"
    date_from: date | None = None
    date_to: date | None = None


class ReportPreviewResponse(BaseModel):
    report_type: str
    title: str
    subtitle: str
    company_name: str
    generated_at: str
    headers: list[str]
    rows: list[list[str]]
    total_rows: int
    summary_metrics: list[dict[str, Any]]