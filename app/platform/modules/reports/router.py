from uuid import UUID
from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.reports.schemas import ReportGenerateRequest
from app.platform.modules.reports.service import PlatformReportService
from app.shared.guards.platform_guard import get_current_platform_user
from app.shared.models.user import User

router = APIRouter(prefix="/reports", tags=["Works24 Report Generation"])


@router.get("/options", status_code=status.HTTP_200_OK)
async def get_available_reports(
    current_user: User = Depends(get_current_platform_user),
):
    return {
        "employer_reports": [
            {
                "report_type": "EMPLOYER_JOBS_SUMMARY",
                "title": "Job Postings & Performance Report",
                "description": "Summary of all published, draft, paused, and closed job listings with views and applicant totals.",
            },
            {
                "report_type": "EMPLOYER_APPLICANTS_PIPELINE",
                "title": "Applicant Funnel & ATS Pipeline Report",
                "description": "Candidate pipeline stages, AI fit scores, expected compensation, and application dates.",
            },
        ],
        "candidate_reports": [
            {
                "report_type": "CANDIDATE_APPLICATIONS_HISTORY",
                "title": "My Applications Tracker Report",
                "description": "Complete log of your submitted job applications, match scores, and current hiring stages.",
            },
            {
                "report_type": "CANDIDATE_PROFILE_READINESS",
                "title": "Profile & Career Readiness Summary",
                "description": "Snapshot of your profile completeness, Works24 Pulse score, and CV sync alignment.",
            },
        ],
        "supported_formats": ["pdf", "csv"],
    }


@router.post("/generate", status_code=status.HTTP_200_OK)
async def generate_downloadable_report(
    payload: ReportGenerateRequest,
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    header_uuid = UUID(x_company_id) if x_company_id else None
    file_bytes, filename, media_type = await PlatformReportService.generate_report(
        db=db,
        user=current_user,
        payload=payload,
        header_company_id=header_uuid,
    )
    return Response(
        content=file_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )