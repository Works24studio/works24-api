import csv
import io
from datetime import datetime, timezone
from uuid import UUID

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import EmployerRegistrationRequiredError, ResourceNotFoundError
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.cv_intelligence.report_generator import (
    W24_BORDER,
    W24_GOLD,
    W24_GOLD_SOFT,
    W24_NAVY,
    W24_NAVY_LIGHT,
    W24_TEXT,
    _draw_page_chrome,
    _esc,
)
from app.platform.modules.reports.schemas import ReportGenerateRequest
from app.shared.models.application import JobApplication
from app.shared.models.company import Company, CompanyMember
from app.shared.models.job import Job
from app.shared.models.user import User


def _build_tabular_pdf(title: str, subtitle: str, headers: list[str], rows: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=32 * mm,
        bottomMargin=20 * mm,
        title=title,
        author="Works24",
    )
    styles = getSampleStyleSheet()
    style_h1 = ParagraphStyle("RH1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=13, textColor=W24_NAVY)
    style_sub = ParagraphStyle("RSub", parent=styles["Normal"], fontName="Helvetica", fontSize=9, textColor=W24_TEXT)
    style_cell = ParagraphStyle("RCell", parent=styles["Normal"], fontName="Helvetica", fontSize=8, leading=11, textColor=W24_TEXT)

    story = [
        Paragraph(_esc(title), style_h1),
        Paragraph(_esc(subtitle), style_sub),
        Spacer(1, 5 * mm),
    ]

    table_data = [[Paragraph(f"<b>{_esc(h)}</b>", ParagraphStyle("RTH", fontSize=8, textColor=colors.white)) for h in headers]]
    for row in rows:
        table_data.append([Paragraph(_esc(cell), style_cell) for cell in row])

    col_w = (180 * mm) / max(1, len(headers))
    tbl = Table(table_data, colWidths=[col_w] * len(headers), repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), W24_NAVY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, W24_NAVY_LIGHT]),
                ("GRID", (0, 0), (-1, -1), 0.5, W24_BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(tbl)
    doc.build(story, onFirstPage=_draw_page_chrome, onLaterPages=_draw_page_chrome)
    return buf.getvalue()


def _build_csv(headers: list[str], rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class PlatformReportService:
    @staticmethod
    async def generate_report(
        db: AsyncSession,
        user: User,
        payload: ReportGenerateRequest,
        header_company_id: UUID | None = None,
    ) -> tuple[bytes, str, str]:
        generated_stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        target_company_id = payload.company_id or header_company_id

        if payload.report_type in ("EMPLOYER_JOBS_SUMMARY", "EMPLOYER_APPLICANTS_PIPELINE"):
            if not target_company_id:
                member = (
                    await db.execute(
                        select(CompanyMember).where(
                            CompanyMember.user_id == user.id,
                            CompanyMember.membership_status == "ACTIVE",
                        ).limit(1)
                    )
                ).scalar_one_or_none()
                if not member:
                    raise EmployerRegistrationRequiredError()
                target_company_id = member.company_id

            company = (await db.execute(select(Company).where(Company.id == target_company_id))).scalar_one_or_none()
            if not company:
                raise ResourceNotFoundError("Company workspace not found.")

            if payload.report_type == "EMPLOYER_JOBS_SUMMARY":
                jobs = (
                    await db.execute(
                        select(Job).where(Job.company_id == company.id).order_by(Job.created_at.desc())
                    )
                ).scalars().all()
                headers = ["Job Title", "Department", "Location", "Status", "Openings", "Views", "Applicants"]
                rows = [
                    [
                        j.job_title,
                        j.department or "-",
                        j.job_location or j.workplace_type or "-",
                        j.status,
                        str(j.number_of_openings or 1),
                        str(j.views_count or 0),
                        str(j.applications_count or 0),
                    ]
                    for j in jobs
                ] or [["No jobs found", "-", "-", "-", "-", "-", "-"]]
                title = f"{company.name} — Job Postings & Performance Report"
                subtitle = f"Total Listings: {len(jobs)} | Generated on {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}"
                filename = f"Works24_Jobs_Report_{generated_stamp}.{payload.format}"
            else:
                stmt = (
                    select(JobApplication)
                    .options(selectinload(JobApplication.job), selectinload(JobApplication.candidate_profile))
                    .where(JobApplication.company_id == company.id)
                    .order_by(JobApplication.applied_at.desc())
                )
                if payload.job_id:
                    stmt = stmt.where(JobApplication.job_id == payload.job_id)
                apps = (await db.execute(stmt)).scalars().all()
                headers = ["Candidate", "Role Applied", "Stage", "AI Fit %", "Expected CTC (LPA)", "Applied On"]
                rows = [
                    [
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        a.job.job_title if a.job else "-",
                        a.status,
                        f"{a.ai_match_score}%",
                        str(a.expected_ctc_lpa) if a.expected_ctc_lpa is not None else "-",
                        a.applied_at.strftime("%d %b %Y") if a.applied_at else "-",
                    ]
                    for a in apps
                ] or [["No applications found", "-", "-", "-", "-", "-"]]
                title = f"{company.name} — Applicant Funnel Report"
                subtitle = f"Total Applicants: {len(apps)} | Generated on {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}"
                filename = f"Works24_Applicants_Report_{generated_stamp}.{payload.format}"
        else:
            profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
            if not profile:
                raise ResourceNotFoundError("Candidate profile not found.")

            if payload.report_type == "CANDIDATE_APPLICATIONS_HISTORY":
                apps = (
                    await db.execute(
                        select(JobApplication)
                        .options(selectinload(JobApplication.job).selectinload(Job.company))
                        .where(JobApplication.candidate_profile_id == profile.id)
                        .order_by(JobApplication.applied_at.desc())
                    )
                ).scalars().all()
                headers = ["Job Title", "Organisation", "Location", "Status", "Match Score", "Applied Date"]
                rows = [
                    [
                        a.job.job_title if a.job else "-",
                        a.job.company.name if (a.job and a.job.company) else "-",
                        (a.job.job_location or a.job.workplace_type) if a.job else "-",
                        a.status,
                        f"{a.ai_match_score}%",
                        a.applied_at.strftime("%d %b %Y") if a.applied_at else "-",
                    ]
                    for a in apps
                ] or [["No applications submitted yet", "-", "-", "-", "-", "-"]]
                title = f"{profile.full_name} — Job Applications Report"
                subtitle = f"Total Applications: {len(apps)} | Generated on {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}"
                filename = f"Works24_My_Applications_{generated_stamp}.{payload.format}"
            else:
                headers = ["Profile Metric", "Current Value"]
                rows = [
                    ["Full Name", profile.full_name or "-"],
                    ["Current City", profile.current_city or "-"],
                    ["Headline", profile.headline or "Not added"],
                    ["Experience Mode", profile.experience_mode or "-"],
                    ["Profile Completeness", f"{profile.completeness_score or 0}%"],
                    ["Resume Uploaded", profile.cv_filename or "No CV uploaded"],
                    ["Works24 Pulse Score", f"{profile.cv_quality_score}/10" if profile.cv_quality_score is not None else "Not scored"],
                    ["CV–Profile Sync Match", f"{profile.cv_match_score}%" if profile.cv_match_score is not None else "Not synced"],
                    ["Total Skills Listed", str(len(profile.skills or []))],
                ]
                title = f"{profile.full_name} — Career Readiness Summary"
                subtitle = f"Generated on {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}"
                filename = f"Works24_Readiness_Summary_{generated_stamp}.{payload.format}"

        if payload.format == "csv":
            return _build_csv(headers, rows), filename, "text/csv; charset=utf-8"
        return _build_tabular_pdf(title, subtitle, headers, rows), filename, "application/pdf"