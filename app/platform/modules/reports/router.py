from uuid import UUID
from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.reports.schemas import ReportGenerateRequest, ReportPreviewResponse
from app.platform.modules.reports.service import PlatformReportService
from app.shared.guards.platform_guard import get_current_platform_user
from app.shared.models.user import User

router = APIRouter(prefix="/reports", tags=["Works24 Reports & Analytics"])


@router.get("/options", status_code=status.HTTP_200_OK)
async def get_available_reports(
    current_user: User = Depends(get_current_platform_user),
):
    return {
        "employer_reports": [
            {
                "report_type": "EMPLOYER_JOB_POSTING",
                "title": "Job Posting Report",
                "description": "Active, draft, paused, closed and expired jobs.",
                "priority": "Essential",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_JOBS_SUMMARY",
                "title": "Job Performance Report",
                "description": "Job views, applications and conversion rates.",
                "priority": "Essential",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_CANDIDATE_REPORT",
                "title": "Candidate Report",
                "description": "Candidate details, skills, experience and expected CTC.",
                "priority": "Essential",
                "restricted": True,
            },
            {
                "report_type": "EMPLOYER_APPLICANTS_PIPELINE",
                "title": "Application Status Report",
                "description": "Applied, shortlisted, rejected, selected and hired candidates.",
                "priority": "Essential",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_INTERVIEW_REPORT",
                "title": "Interview Report",
                "description": "Scheduled, completed, cancelled and pending interviews.",
                "priority": "Essential",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_HIRING_REPORT",
                "title": "Hiring Report",
                "description": "Selected candidates, offered CTC, joining date and joining status.",
                "priority": "Essential",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_AI_MATCH_REPORT",
                "title": "AI Match Report",
                "description": "Candidate match scores, matching skills and skill gaps.",
                "priority": "Advanced",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_RECRUITMENT_PERFORMANCE",
                "title": "Recruitment Performance Report",
                "description": "Time to hire, hiring ratio and recruitment efficiency.",
                "priority": "Advanced",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_TEAM_PERFORMANCE",
                "title": "Team Performance Report",
                "description": "Recruiter-wise jobs, shortlisting, interviews and hiring.",
                "priority": "Advanced",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_RESUME_DOWNLOAD",
                "title": "Resume Download Report",
                "description": "Downloaded resumes, download dates and credit usage.",
                "priority": "Advanced",
                "restricted": False,
            },
            {
                "report_type": "EMPLOYER_SUBSCRIPTION_USAGE",
                "title": "Subscription & Usage Report",
                "description": "Active plan, job credits, resume credits and expiry.",
                "priority": "Essential",
                "restricted": True,
            },
            {
                "report_type": "EMPLOYER_PAYMENT_INVOICE",
                "title": "Payment & Invoice Report",
                "description": "Payments, invoices and transaction history.",
                "priority": "Essential",
                "restricted": True,
            },
        ],
        "candidate_reports": [
            {
                "report_type": "CANDIDATE_APPLICATIONS_HISTORY",
                "title": "My Applications Tracker Report",
                "description": "Complete log of your submitted job applications, AI Match Scores, and current hiring stages.",
                "priority": "Essential",
                "restricted": False,
            },
            {
                "report_type": "CANDIDATE_PROFILE_READINESS",
                "title": "Profile & Career Readiness Summary",
                "description": "Snapshot of your profile completeness, CV quality score, and CV sync alignment.",
                "priority": "Essential",
                "restricted": False,
            },
        ],
        "supported_formats": ["xlsx", "pdf", "csv"],
    }


@router.post("/preview", response_model=ReportPreviewResponse, status_code=status.HTTP_200_OK)
async def preview_report(
    payload: ReportGenerateRequest,
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    header_uuid = UUID(x_company_id) if x_company_id else None
    data = await PlatformReportService.build_report_dataset(
        db=db,
        user=current_user,
        payload=payload,
        header_company_id=header_uuid,
    )
    return ReportPreviewResponse(
        report_type=payload.report_type,
        title=data["title"],
        subtitle=data["subtitle"],
        company_name=data["company_name"],
        generated_at=data["generated_at"],
        headers=data["headers"],
        rows=data["rows"][:100],
        total_rows=data["total_rows"],
        summary_metrics=data["summary_metrics"],
    )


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