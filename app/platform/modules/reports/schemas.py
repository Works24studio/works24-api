from datetime import date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel


class ReportGenerateRequest(BaseModel):
    report_type: Literal[
        "EMPLOYER_JOBS_SUMMARY",
        "EMPLOYER_APPLICANTS_PIPELINE",
        "CANDIDATE_APPLICATIONS_HISTORY",
        "CANDIDATE_PROFILE_READINESS",
    ]
    format: Literal["pdf", "csv"] = "pdf"
    company_id: UUID | None = None
    job_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None