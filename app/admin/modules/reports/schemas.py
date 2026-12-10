from datetime import date
from typing import Any, Literal
from pydantic import BaseModel

AdminReportCategory = Literal[
    "BUSINESS_GROWTH",
    "EMPLOYER_CONSULTANCY",
    "CANDIDATE",
    "JOBS_RECRUITMENT",
    "REVENUE_SUBSCRIPTIONS",
    "AI_RESUME_DB",
    "ADMIN_SECURITY",
]

AdminDatePreset = Literal[
    "ALL",
    "TODAY",
    "YESTERDAY",
    "LAST_7_DAYS",
    "LAST_30_DAYS",
    "MONTHLY",
    "YEARLY",
    "CUSTOM",
]


class AdminReportRequest(BaseModel):
    report_key: str
    format: Literal["xlsx", "pdf", "csv"] = "xlsx"
    date_preset: AdminDatePreset = "ALL"
    date_from: date | None = None
    date_to: date | None = None
    location: str | None = None
    industry: str | None = None
    account_type: str | None = None
    status: str | None = None
    plan: str | None = None
    mask_pii: bool = False


class AdminReportPreviewResponse(BaseModel):
    report_key: str
    title: str
    subtitle: str
    generated_at: str
    pii_masked: bool
    headers: list[str]
    rows: list[list[str]]
    total_rows: int
    summary_metrics: list[dict[str, Any]]