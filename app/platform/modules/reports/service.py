from fastapi import HTTPException, status
import csv
import io
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    EmployerRegistrationRequiredError,
    ResourceNotFoundError,
)
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.cv_intelligence.report_generator import (
    W24_BORDER,
    W24_NAVY,
    W24_NAVY_LIGHT,
    W24_TEXT,
    _draw_page_chrome,
    _esc,
)
from app.platform.modules.reports.schemas import ReportGenerateRequest
from app.shared.models.application import ApplicationStatusEvent, JobApplication
from app.shared.models.company import Company, CompanyMember
from app.shared.models.job import Job
from app.shared.models.user import User

EMPLOYER_REPORT_TYPES = {
    "EMPLOYER_JOB_POSTING",
    "EMPLOYER_JOBS_SUMMARY",
    "EMPLOYER_CANDIDATE_REPORT",
    "EMPLOYER_APPLICANTS_PIPELINE",
    "EMPLOYER_INTERVIEW_REPORT",
    "EMPLOYER_HIRING_REPORT",
    "EMPLOYER_SUBSCRIPTION_USAGE",
    "EMPLOYER_PAYMENT_INVOICE",
    "EMPLOYER_AI_MATCH_REPORT",
    "EMPLOYER_RECRUITMENT_PERFORMANCE",
    "EMPLOYER_TEAM_PERFORMANCE",
    "EMPLOYER_RESUME_DOWNLOAD",
}

RESTRICTED_ADMIN_REPORTS = {
    "EMPLOYER_CANDIDATE_REPORT",
    "EMPLOYER_SUBSCRIPTION_USAGE",
    "EMPLOYER_PAYMENT_INVOICE",
}


def _resolve_date_window(payload: ReportGenerateRequest) -> tuple[datetime | None, datetime | None, str]:
    now = datetime.now(timezone.utc)
    preset = payload.date_preset or "ALL"

    if preset == "TODAY":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, now, "Today"
    if preset == "LAST_7_DAYS":
        return now - timedelta(days=7), now, "Last 7 Days"
    if preset == "LAST_30_DAYS":
        return now - timedelta(days=30), now, "Last 30 Days"
    if preset == "THIS_MONTH":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return start, now, "This Month"
    if preset == "CUSTOM" and (payload.date_from or payload.date_to):
        start = (
            datetime.combine(payload.date_from, datetime.min.time(), tzinfo=timezone.utc)
            if payload.date_from
            else None
        )
        end = (
            datetime.combine(payload.date_to, datetime.max.time(), tzinfo=timezone.utc)
            if payload.date_to
            else None
        )
        label = f"{payload.date_from or 'Start'} to {payload.date_to or 'Now'}"
        return start, end, label
    return None, None, "All Time"


def _build_colored_excel(
    sheet_name: str,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list[str]],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31]
    ws.views.sheetView[0].showGridLines = True

    # Works24 Brand Palette
    fill_banner = PatternFill("solid", fgColor="FBF7F0")
    fill_meta = PatternFill("solid", fgColor="FFFFFF")
    fill_header = PatternFill("solid", fgColor="041E42")
    fill_zebra = PatternFill("solid", fgColor="F8FAFC")
    fill_white = PatternFill("solid", fgColor="FFFFFF")

    # Semantic status / score tints
    fill_green = PatternFill("solid", fgColor="ECFDF5")
    font_green = Font(name="Calibri", size=10, bold=True, color="065F46")
    fill_gold = PatternFill("solid", fgColor="FBF7F0")
    font_gold = Font(name="Calibri", size=10, bold=True, color="9A6F26")
    fill_red = PatternFill("solid", fgColor="FEF2F2")
    font_red = Font(name="Calibri", size=10, bold=True, color="991B1B")
    fill_blue = PatternFill("solid", fgColor="EFF6FF")
    font_blue = Font(name="Calibri", size=10, bold=True, color="1D4ED8")

    font_banner = Font(name="Calibri", size=13, bold=True, color="041E42")
    font_meta = Font(name="Calibri", size=9, italic=True, color="475569")
    font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_body = Font(name="Calibri", size=10, color="0F172A")

    border_header = Border(
        bottom=Side(style="medium", color="C69749"),
        top=Side(style="thin", color="041E42"),
    )
    border_cell = Border(
        bottom=Side(style="thin", color="E2E8F0"),
        right=Side(style="thin", color="F1F5F9"),
    )

    col_count = max(1, len(headers))

    # Row 1: Works24 Branded Banner
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=col_count)
    c1 = ws.cell(row=1, column=1, value=f"WORKS24  |  {title}")
    c1.font = font_banner
    c1.fill = fill_banner
    c1.alignment = Alignment(vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[1].height = 28

    # Row 2: Subtitle & Metadata
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_count)
    c2 = ws.cell(row=2, column=1, value=subtitle)
    c2.font = font_meta
    c2.fill = fill_meta
    c2.alignment = Alignment(vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[2].height = 20

    # Row 3: Deep Navy Header with Gold Underline
    ws.row_dimensions[3].height = 26
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=3, column=col_idx, value=h)
        cell.font = font_header
        cell.fill = fill_header
        cell.border = border_header
        cell.alignment = Alignment(vertical="center", horizontal="left", wrap_text=False)

    # Data Rows (Row 4+)
    positive_tokens = {"PUBLISHED", "ACTIVE", "HIRED", "OFFERED", "COMPLETED", "PAID", "VERIFIED"}
    warning_tokens = {"SHORTLISTED", "INTERVIEW_SCHEDULED", "INTERVIEW SCHEDULED", "PENDING", "PENDING_REVIEW", "PAUSED"}
    negative_tokens = {"REJECTED", "CLOSED", "EXPIRED", "CANCELLED", "WITHDRAWN", "FAILED"}
    info_tokens = {"VIEWED", "APPLIED", "DRAFT"}

    col_widths = [len(str(h)) + 6 for h in headers]

    for r_idx, row in enumerate(rows, start=4):
        ws.row_dimensions[r_idx].height = 22
        base_fill = fill_zebra if r_idx % 2 == 1 else fill_white

        for col_idx, raw_val in enumerate(row, start=1):
            val_str = " ".join(str(raw_val if raw_val is not None else "—").split())
            cell = ws.cell(row=r_idx, column=col_idx, value=val_str)
            cell.font = font_body
            cell.fill = base_fill
            cell.border = border_cell

            upper = val_str.upper()
            is_numeric_like = val_str.endswith("%") or val_str.replace(".", "", 1).isdigit()
            cell.alignment = Alignment(
                vertical="center",
                horizontal="center" if is_numeric_like else "left",
                wrap_text=False,
            )

            # Apply semantic colour highlights for status & match %
            if upper in positive_tokens:
                cell.fill = fill_green
                cell.font = font_green
                cell.alignment = Alignment(vertical="center", horizontal="center")
            elif upper in warning_tokens:
                cell.fill = fill_gold
                cell.font = font_gold
                cell.alignment = Alignment(vertical="center", horizontal="center")
            elif upper in negative_tokens:
                cell.fill = fill_red
                cell.font = font_red
                cell.alignment = Alignment(vertical="center", horizontal="center")
            elif upper in info_tokens:
                cell.fill = fill_blue
                cell.font = font_blue
                cell.alignment = Alignment(vertical="center", horizontal="center")
            elif val_str.endswith("%"):
                try:
                    pct = float(val_str.rstrip("%"))
                    if pct >= 75:
                        cell.fill = fill_green
                        cell.font = font_green
                    elif pct >= 50:
                        cell.fill = fill_gold
                        cell.font = font_gold
                except ValueError:
                    pass

            col_widths[col_idx - 1] = min(46, max(col_widths[col_idx - 1], len(val_str) + 4))

    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = max(12, width)

    ws.freeze_panes = "A4"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_tabular_pdf(title: str, subtitle: str, headers: list[str], rows: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    page_size = landscape(A4) if len(headers) > 6 else A4
    usable_w = (267 if len(headers) > 6 else 180) * mm

    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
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
    style_cell = ParagraphStyle("RCell", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, leading=10, textColor=W24_TEXT)

    story = [
        Paragraph(_esc(title), style_h1),
        Paragraph(_esc(subtitle), style_sub),
        Spacer(1, 5 * mm),
    ]

    table_data = [[Paragraph(f"<b>{_esc(h)}</b>", ParagraphStyle("RTH", fontSize=8, textColor=colors.white)) for h in headers]]
    for row in rows:
        table_data.append([Paragraph(_esc(cell), style_cell) for cell in row])

    col_w = usable_w / max(1, len(headers))
    tbl = Table(table_data, colWidths=[col_w] * len(headers), repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), W24_NAVY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, W24_NAVY_LIGHT]),
                ("GRID", (0, 0), (-1, -1), 0.5, W24_BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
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
    async def _resolve_company_and_access(
        db: AsyncSession,
        user: User,
        payload: ReportGenerateRequest,
        header_company_id: UUID | None,
    ) -> tuple[Company, CompanyMember]:
        target_company_id = payload.company_id or header_company_id
        stmt = select(CompanyMember).where(
            CompanyMember.user_id == user.id,
            CompanyMember.membership_status == "ACTIVE",
        )
        if target_company_id:
            stmt = stmt.where(CompanyMember.company_id == target_company_id)

        member = (await db.execute(stmt.limit(1))).scalar_one_or_none()
        if not member:
            raise EmployerRegistrationRequiredError()

        company = (await db.execute(select(Company).where(Company.id == member.company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("Company workspace not found.")

        # Access permissions: restrict sensitive candidate & billing reports to authorised admins
        if payload.report_type in RESTRICTED_ADMIN_REPORTS:
            role_names = set()
            for r in getattr(user, "roles", []) or []:
                role_names.add(str(getattr(r, "name", r)).upper())
            for r in getattr(member, "roles", []) or []:
                role_names.add(str(getattr(r, "name", r)).upper())
            is_authorized = (
                not role_names
                or bool(role_names.intersection({"EMPLOYER_ADMIN", "COMPANY_OWNER", "SUPER_ADMIN", "ADMIN"}))
            )
            if not is_authorized:
                        raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only authorised Employer Admins can view or export sensitive candidate and billing reports.",
    )

        return company, member

    @staticmethod
    async def build_report_dataset(
        db: AsyncSession,
        user: User,
        payload: ReportGenerateRequest,
        header_company_id: UUID | None = None,
    ) -> dict:
        now_utc = datetime.now(timezone.utc)
        now_label = now_utc.strftime("%d %b %Y, %H:%M UTC")
        date_from, date_to, date_label = _resolve_date_window(payload)

        if payload.report_type in EMPLOYER_REPORT_TYPES:
            company, _ = await PlatformReportService._resolve_company_and_access(
                db, user, payload, header_company_id
            )

            # Base filtered jobs query
            jobs_stmt = select(Job).where(Job.company_id == company.id)
            if payload.job_id:
                jobs_stmt = jobs_stmt.where(Job.id == payload.job_id)
            if payload.department:
                jobs_stmt = jobs_stmt.where(Job.department.ilike(f"%{payload.department.strip()}%"))
            if payload.location:
                jobs_stmt = jobs_stmt.where(Job.job_location.ilike(f"%{payload.location.strip()}%"))
            if payload.job_status and payload.job_status != "ALL":
                jobs_stmt = jobs_stmt.where(Job.status == payload.job_status)
            if payload.recruiter_id:
                jobs_stmt = jobs_stmt.where(Job.created_by_user_id == payload.recruiter_id)
            if date_from:
                jobs_stmt = jobs_stmt.where(Job.created_at >= date_from)
            if date_to:
                jobs_stmt = jobs_stmt.where(Job.created_at <= date_to)
            jobs = (await db.execute(jobs_stmt.order_by(Job.created_at.desc()))).scalars().all()
            job_ids = [j.id for j in jobs]

            # Base filtered applications query
            apps_stmt = (
                select(JobApplication)
                .options(
                    selectinload(JobApplication.job),
                    selectinload(JobApplication.candidate_profile),
                    selectinload(JobApplication.events),
                )
                .where(JobApplication.company_id == company.id)
                .order_by(JobApplication.applied_at.desc())
            )
            if payload.job_id:
                apps_stmt = apps_stmt.where(JobApplication.job_id == payload.job_id)
            elif payload.department or payload.location or payload.job_status or payload.recruiter_id:
                if job_ids:
                    apps_stmt = apps_stmt.where(JobApplication.job_id.in_(job_ids))
                else:
                    apps_stmt = apps_stmt.where(False)
            if date_from:
                apps_stmt = apps_stmt.where(JobApplication.applied_at >= date_from)
            if date_to:
                apps_stmt = apps_stmt.where(JobApplication.applied_at <= date_to)
            apps = (await db.execute(apps_stmt)).scalars().all()

            rt = payload.report_type
            sheet_name = "Works24_Report"
            summary_metrics: list[dict] = []

            if rt == "EMPLOYER_JOB_POSTING":
                sheet_name = "Job_Posting_Report"
                title = f"{company.name} — Job Posting Report"
                headers = ["Job Title", "Department", "Location", "Work Mode", "Status", "Openings", "Deadline", "Created On"]
                rows = [
                    [
                        j.job_title,
                        j.department or "—",
                        j.job_location or "India",
                        j.workplace_type or "—",
                        j.status,
                        str(j.number_of_openings or 1),
                        j.application_deadline.strftime("%d %b %Y") if j.application_deadline else "—",
                        j.created_at.strftime("%d %b %Y") if j.created_at else "—",
                    ]
                    for j in jobs
                ]
                summary_metrics = [
                    {"label": "Total Jobs", "value": len(jobs)},
                    {"label": "Published", "value": sum(1 for j in jobs if j.status == "PUBLISHED")},
                    {"label": "Drafts", "value": sum(1 for j in jobs if j.status == "DRAFT")},
                    {"label": "Paused / Closed", "value": sum(1 for j in jobs if j.status in ("PAUSED", "CLOSED"))},
                ]

            elif rt == "EMPLOYER_JOBS_SUMMARY":
                sheet_name = "Job_Performance"
                title = f"{company.name} — Job Performance Report"
                headers = ["Job Title", "Department", "Location", "Status", "Views", "Applications", "Conversion %"]
                rows = []
                for j in jobs:
                    v = j.views_count or 0
                    a = j.applications_count or 0
                    conv = f"{round((a / v) * 100, 1)}%" if v > 0 else "0.0%"
                    rows.append([j.job_title, j.department or "—", j.job_location or "India", j.status, str(v), str(a), conv])
                total_views = sum(j.views_count or 0 for j in jobs)
                total_apps = sum(j.applications_count or 0 for j in jobs)
                summary_metrics = [
                    {"label": "Total Listings", "value": len(jobs)},
                    {"label": "Total Views", "value": total_views},
                    {"label": "Total Applications", "value": total_apps},
                    {"label": "Avg Conversion", "value": f"{round((total_apps / total_views) * 100, 1)}%" if total_views else "0%"},
                ]

            elif rt == "EMPLOYER_CANDIDATE_REPORT":
                sheet_name = "Candidate_Report"
                title = f"{company.name} — Candidate Report"
                headers = ["Candidate Name", "Role Applied", "Current City", "Experience", "Expected CTC (LPA)", "Notice (Days)", "Top Skills"]
                rows = []
                for a in apps:
                    cp = a.candidate_profile
                    exp_months = getattr(cp, "total_experience_months", 0) or 0
                    exp_label = f"{exp_months // 12}y {exp_months % 12}m" if exp_months else "Fresher"
                    skills = ", ".join(
                        [getattr(s, "canonical_name", None) or getattr(s, "raw_name", str(s)) for s in (getattr(cp, "skills", None) or [])[:5]]
                    ) or "—"
                    rows.append([
                        cp.full_name if cp else "Candidate",
                        a.job.job_title if a.job else "—",
                        (cp.current_city or "—") if cp else "—",
                        exp_label,
                        str(a.expected_ctc_lpa) if a.expected_ctc_lpa is not None else "—",
                        "Immediate" if a.notice_period_days == 0 else (str(a.notice_period_days) if a.notice_period_days is not None else "—"),
                        skills,
                    ])
                summary_metrics = [
                    {"label": "Total Candidates", "value": len(apps)},
                    {"label": "Shortlisted+", "value": sum(1 for a in apps if a.status in ("SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED"))},
                ]

            elif rt == "EMPLOYER_APPLICANTS_PIPELINE":
                sheet_name = "Application_Status"
                title = f"{company.name} — Application Status Report"
                headers = ["Candidate", "Role Applied", "Status", "AI Match Score", "Expected CTC (LPA)", "Notice Period", "Applied On"]
                rows = [
                    [
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        a.job.job_title if a.job else "—",
                        a.status.replace("_", " "),
                        f"{a.ai_match_score}%",
                        str(a.expected_ctc_lpa) if a.expected_ctc_lpa is not None else "—",
                        "Immediate" if a.notice_period_days == 0 else (f"{a.notice_period_days} Days" if a.notice_period_days is not None else "—"),
                        a.applied_at.strftime("%d %b %Y") if a.applied_at else "—",
                    ]
                    for a in apps
                ]
                summary_metrics = [
                    {"label": "Total Applications", "value": len(apps)},
                    {"label": "Shortlisted", "value": sum(1 for a in apps if a.status == "SHORTLISTED")},
                    {"label": "Interviews", "value": sum(1 for a in apps if a.status == "INTERVIEW_SCHEDULED")},
                    {"label": "Hired", "value": sum(1 for a in apps if a.status == "HIRED")},
                ]

            elif rt == "EMPLOYER_INTERVIEW_REPORT":
                sheet_name = "Interview_Report"
                title = f"{company.name} — Interview Report"
                interview_apps = [a for a in apps if a.status == "INTERVIEW_SCHEDULED" or a.interview_scheduled_at or a.interview_details_json]
                headers = ["Candidate", "Role Applied", "Interview Status", "Scheduled For", "Mode", "Interviewer", "Meeting / Venue"]
                rows = []
                for a in interview_apps:
                    d = a.interview_details_json or {}
                    i_status = "COMPLETED" if a.status in ("OFFERED", "HIRED") else ("CANCELLED" if a.status in ("REJECTED", "WITHDRAWN") else "SCHEDULED")
                    rows.append([
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        a.job.job_title if a.job else "—",
                        i_status,
                        str(d.get("scheduled_for") or (a.interview_scheduled_at.strftime("%d %b %Y") if a.interview_scheduled_at else "Pending")),
                        str(d.get("mode") or "—"),
                        str(d.get("interviewer_name") or "—"),
                        str(d.get("meeting_link_or_address") or "—"),
                    ])
                summary_metrics = [
                    {"label": "Total Interviews", "value": len(interview_apps)},
                    {"label": "Scheduled", "value": sum(1 for a in interview_apps if a.status == "INTERVIEW_SCHEDULED")},
                    {"label": "Completed", "value": sum(1 for a in interview_apps if a.status in ("OFFERED", "HIRED"))},
                ]

            elif rt == "EMPLOYER_HIRING_REPORT":
                sheet_name = "Hiring_Report"
                title = f"{company.name} — Hiring Report"
                hired_apps = [a for a in apps if a.status in ("OFFERED", "HIRED")]
                headers = ["Candidate", "Role Selected For", "Hiring Status", "Expected / Offered CTC (LPA)", "Notice Period", "Applied On", "Updated On"]
                rows = [
                    [
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        a.job.job_title if a.job else "—",
                        a.status,
                        str(a.expected_ctc_lpa) if a.expected_ctc_lpa is not None else "—",
                        "Immediate" if a.notice_period_days == 0 else (f"{a.notice_period_days} Days" if a.notice_period_days is not None else "—"),
                        a.applied_at.strftime("%d %b %Y") if a.applied_at else "—",
                        a.updated_at.strftime("%d %b %Y") if a.updated_at else "—",
                    ]
                    for a in hired_apps
                ]
                summary_metrics = [
                    {"label": "Offered", "value": sum(1 for a in hired_apps if a.status == "OFFERED")},
                    {"label": "Hired", "value": sum(1 for a in hired_apps if a.status == "HIRED")},
                ]

            elif rt == "EMPLOYER_AI_MATCH_REPORT":
                sheet_name = "AI_Match_Report"
                title = f"{company.name} — AI Match Report"
                headers = ["Candidate", "Role Applied", "AI Match Score", "Matched Skills", "Missing Skills", "Match Summary"]
                rows = []
                for a in apps:
                    sg = a.skill_gap_snapshot or {}
                    matched = ", ".join(sg.get("matched_skills") or []) or "—"
                    missing = ", ".join(sg.get("missing_skills") or []) or "—"
                    rows.append([
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        a.job.job_title if a.job else "—",
                        f"{a.ai_match_score}%",
                        matched,
                        missing,
                        a.ai_match_summary or "—",
                    ])
                avg_score = round(sum(a.ai_match_score for a in apps) / len(apps), 1) if apps else 0
                summary_metrics = [
                    {"label": "Evaluated Candidates", "value": len(apps)},
                    {"label": "Avg AI Match Score", "value": f"{avg_score}%"},
                    {"label": "Strong Matches (75%+)", "value": sum(1 for a in apps if a.ai_match_score >= 75)},
                ]

            elif rt == "EMPLOYER_RECRUITMENT_PERFORMANCE":
                sheet_name = "Recruitment_Perf"
                title = f"{company.name} — Recruitment Performance Report"
                headers = ["Job Title", "Total Apps", "Shortlisted", "Interviews", "Hired", "Hiring Ratio %", "Avg Days to Hire"]
                rows = []
                by_job: dict[UUID, list[JobApplication]] = {}
                for a in apps:
                    by_job.setdefault(a.job_id, []).append(a)
                for j in jobs:
                    j_apps = by_job.get(j.id, [])
                    total_a = len(j_apps)
                    shortlisted = sum(1 for x in j_apps if x.status in ("SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED"))
                    interviews = sum(1 for x in j_apps if x.status in ("INTERVIEW_SCHEDULED", "OFFERED", "HIRED"))
                    hired = [x for x in j_apps if x.status == "HIRED"]
                    ratio = f"{round((len(hired) / total_a) * 100, 1)}%" if total_a else "0.0%"
                    avg_days = (
                        str(round(sum((x.updated_at - x.applied_at).days for x in hired if x.updated_at and x.applied_at) / len(hired), 1))
                        if hired
                        else "—"
                    )
                    rows.append([j.job_title, str(total_a), str(shortlisted), str(interviews), str(len(hired)), ratio, avg_days])
                summary_metrics = [
                    {"label": "Roles Analysed", "value": len(jobs)},
                    {"label": "Total Hires", "value": sum(1 for a in apps if a.status == "HIRED")},
                ]

            elif rt == "EMPLOYER_TEAM_PERFORMANCE":
                sheet_name = "Team_Performance"
                title = f"{company.name} — Team Performance Report"
                members = (
                    await db.execute(
                        select(CompanyMember, User)
                        .join(User, User.id == CompanyMember.user_id)
                        .where(CompanyMember.company_id == company.id)
                    )
                ).all()
                headers = ["Recruiter Email", "Job Title", "Status", "Jobs Posted", "Applications Received", "Shortlisted", "Hired"]
                rows = []
                for mem, u in members:
                    u_jobs = [j for j in jobs if j.created_by_user_id == u.id]
                    u_job_ids = {j.id for j in u_jobs}
                    u_apps = [a for a in apps if a.job_id in u_job_ids]
                    rows.append([
                        u.email,
                        mem.job_title or "Recruiter",
                        mem.membership_status,
                        str(len(u_jobs)),
                        str(len(u_apps)),
                        str(sum(1 for a in u_apps if a.status in ("SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED"))),
                        str(sum(1 for a in u_apps if a.status == "HIRED")),
                    ])
                summary_metrics = [{"label": "Team Members", "value": len(members)}]

            elif rt == "EMPLOYER_RESUME_DOWNLOAD":
                sheet_name = "Resume_Downloads"
                title = f"{company.name} — Resume Download Report"
                viewed_with_cv = [a for a in apps if a.cv_filename_snapshot and a.viewed_at]
                headers = ["Candidate", "Role Applied", "Resume Filename", "Last Viewed / Accessed", "Stage"]
                rows = [
                    [
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        a.job.job_title if a.job else "—",
                        a.cv_filename_snapshot or "—",
                        a.viewed_at.strftime("%d %b %Y, %H:%M") if a.viewed_at else "—",
                        a.status.replace("_", " "),
                    ]
                    for a in viewed_with_cv
                ]
                summary_metrics = [{"label": "Resumes Accessed", "value": len(viewed_with_cv)}]

            elif rt == "EMPLOYER_SUBSCRIPTION_USAGE":
                sheet_name = "Subscription_Usage"
                title = f"{company.name} — Subscription & Usage Report"
                headers = ["Active Plan", "Account Type", "Jobs Published", "Active Openings", "Resume Credits Used", "Status"]
                rows = [
                    [
                        "Works24 Standard Plan",
                        company.account_type.replace("_", " "),
                        str(len(jobs)),
                        str(sum(j.number_of_openings or 1 for j in jobs if j.status == "PUBLISHED")),
                        str(sum(1 for a in apps if a.viewed_at)),
                        "ACTIVE",
                    ]
                ]
                summary_metrics = [{"label": "Plan Status", "value": "ACTIVE"}]

            else:  # EMPLOYER_PAYMENT_INVOICE
                sheet_name = "Payment_Invoices"
                title = f"{company.name} — Payment & Invoice Report"
                headers = ["Invoice #", "Billing Period", "Plan", "Amount (INR)", "Payment Status", "Date"]
                rows = [["No paid invoices recorded yet", date_label, "Free / Trial", "₹0", "PAID", now_utc.strftime("%d %b %Y")]]
                summary_metrics = [{"label": "Total Invoices", "value": 0}]

            if not rows:
                rows = [["No records found for selected filters"] + ["—"] * (len(headers) - 1)]

            subtitle = f"Organisation: {company.name}  |  Period: {date_label}  |  Records: {len(rows)}  |  Generated: {now_label}"
            return {
                "sheet_name": sheet_name,
                "title": title,
                "subtitle": subtitle,
                "company_name": company.name,
                "generated_at": now_label,
                "headers": headers,
                "rows": rows,
                "total_rows": len(rows),
                "summary_metrics": summary_metrics,
            }

        # Candidate Reports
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
            headers = ["Job Title", "Organisation", "Location", "Status", "AI Match Score", "Applied Date"]
            rows = [
                [
                    a.job.job_title if a.job else "—",
                    a.job.company.name if (a.job and a.job.company) else "—",
                    (a.job.job_location or a.job.workplace_type) if a.job else "—",
                    a.status.replace("_", " "),
                    f"{a.ai_match_score}%",
                    a.applied_at.strftime("%d %b %Y") if a.applied_at else "—",
                ]
                for a in apps
            ] or [["No applications submitted yet", "—", "—", "—", "—", "—"]]
            return {
                "sheet_name": "My_Applications",
                "title": f"{profile.full_name} — My Applications Tracker Report",
                "subtitle": f"Total Applications: {len(apps)}  |  Generated: {now_label}",
                "company_name": profile.full_name or "Candidate",
                "generated_at": now_label,
                "headers": headers,
                "rows": rows,
                "total_rows": len(rows),
                "summary_metrics": [{"label": "Total Applications", "value": len(apps)}],
            }

        headers = ["Profile Metric", "Current Value"]
        rows = [
            ["Full Name", profile.full_name or "—"],
            ["Current City", profile.current_city or "—"],
            ["Headline", profile.headline or "Not added"],
            ["Experience Mode", profile.experience_mode or "—"],
            ["Profile Completeness", f"{profile.completeness_score or 0}%"],
            ["Resume Uploaded", profile.cv_filename or "No CV uploaded"],
            ["CV Quality Score", f"{profile.cv_quality_score}/10" if profile.cv_quality_score is not None else "Not scored"],
            ["CV–Profile Sync Match", f"{profile.cv_match_score}%" if profile.cv_match_score is not None else "Not synced"],
            ["Total Skills Listed", str(len(profile.skills or []))],
        ]
        return {
            "sheet_name": "Career_Readiness",
            "title": f"{profile.full_name} — Profile & Career Readiness Summary",
            "subtitle": f"Generated: {now_label}",
            "company_name": profile.full_name or "Candidate",
            "generated_at": now_label,
            "headers": headers,
            "rows": rows,
            "total_rows": len(rows),
            "summary_metrics": [{"label": "Completeness", "value": f"{profile.completeness_score or 0}%"}],
        }

    @staticmethod
    async def generate_report(
        db: AsyncSession,
        user: User,
        payload: ReportGenerateRequest,
        header_company_id: UUID | None = None,
    ) -> tuple[bytes, str, str]:
        data = await PlatformReportService.build_report_dataset(db, user, payload, header_company_id)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        slug = data["sheet_name"]

        if payload.format == "xlsx":
            content = _build_colored_excel(
                data["sheet_name"], data["title"], data["subtitle"], data["headers"], data["rows"]
            )
            return (
                content,
                f"Works24_{slug}_{stamp}.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        if payload.format == "csv":
            return _build_csv(data["headers"], data["rows"]), f"Works24_{slug}_{stamp}.csv", "text/csv; charset=utf-8"

        content = _build_tabular_pdf(data["title"], data["subtitle"], data["headers"], data["rows"])
        return content, f"Works24_{slug}_{stamp}.pdf", "application/pdf"