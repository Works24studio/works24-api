from datetime import datetime, timedelta, timezone
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.reports.service import (
    _build_colored_excel,
    _build_csv,
    _build_tabular_pdf,
)
from app.admin.modules.reports.schemas import AdminReportRequest
from app.shared.models.application import JobApplication
from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile
from app.shared.models.company import Company
from app.shared.models.job import Job
from app.shared.models.support import SupportTicket
from app.shared.models.user import User

ADMIN_REPORT_CATALOG: list[dict] = [
    # 1. Business & Growth Reports (6)
    {"key": "BIZ_PLATFORM_OVERVIEW", "category": "BUSINESS_GROWTH", "title": "Platform Overview Report", "description": "Overall platform activity and business performance."},
    {"key": "BIZ_USER_GROWTH", "category": "BUSINESS_GROWTH", "title": "User Growth Report", "description": "Daily, weekly and monthly registrations."},
    {"key": "BIZ_WEBSITE_TRAFFIC", "category": "BUSINESS_GROWTH", "title": "Website Traffic Report", "description": "Visitors, traffic sources and conversion rates."},
    {"key": "BIZ_USER_ENGAGEMENT", "category": "BUSINESS_GROWTH", "title": "User Engagement Report", "description": "Active users, returning users and platform usage."},
    {"key": "BIZ_REVENUE", "category": "BUSINESS_GROWTH", "title": "Revenue Report", "description": "Daily, monthly and annual revenue."},
    {"key": "BIZ_GROWTH_RETENTION", "category": "BUSINESS_GROWTH", "title": "Business Growth Report", "description": "Growth rate, paid conversions and customer retention."},

    # 2. Employer & Consultancy Reports (6)
    {"key": "EMP_DIRECTORY", "category": "EMPLOYER_CONSULTANCY", "title": "Employer Report", "description": "Registered, active, inactive and suspended employers."},
    {"key": "EMP_CONSULTANCY", "category": "EMPLOYER_CONSULTANCY", "title": "Consultancy Report", "description": "Registered consultancies and recruitment activity."},
    {"key": "EMP_VERIFICATION", "category": "EMPLOYER_CONSULTANCY", "title": "Company Verification Report", "description": "Approved, pending and rejected companies."},
    {"key": "EMP_ACTIVITY", "category": "EMPLOYER_CONSULTANCY", "title": "Employer Activity Report", "description": "Job postings, resume downloads and last login."},
    {"key": "EMP_PERFORMANCE", "category": "EMPLOYER_CONSULTANCY", "title": "Employer Performance Report", "description": "Applications, interviews and hiring performance."},
    {"key": "EMP_SUBSCRIPTION", "category": "EMPLOYER_CONSULTANCY", "title": "Employer Subscription Report", "description": "Free and paid employers, plans and expiry dates."},

    # 3. Candidate Reports (6)
    {"key": "CAND_REGISTRATION", "category": "CANDIDATE", "title": "Candidate Registration Report", "description": "Total and newly registered candidates."},
    {"key": "CAND_PROFILE", "category": "CANDIDATE", "title": "Candidate Profile Report", "description": "Education, experience, skills and location."},
    {"key": "CAND_COMPLETION", "category": "CANDIDATE", "title": "Profile Completion Report", "description": "Complete and incomplete profiles."},
    {"key": "CAND_ACTIVITY", "category": "CANDIDATE", "title": "Candidate Activity Report", "description": "Active candidates, job searches and applications."},
    {"key": "CAND_RESUME_QUALITY", "category": "CANDIDATE", "title": "Resume Quality Report", "description": "CV quality scores and resume completeness."},
    {"key": "CAND_HIRING", "category": "CANDIDATE", "title": "Candidate Hiring Report", "description": "Selected, hired and joined candidates."},

    # 4. Jobs & Recruitment Reports (8)
    {"key": "JOB_POSTING", "category": "JOBS_RECRUITMENT", "title": "Job Posting Report", "description": "Published, draft, paused, closed and expired jobs."},
    {"key": "JOB_APPROVAL", "category": "JOBS_RECRUITMENT", "title": "Job Approval Report", "description": "Approved, pending and rejected jobs."},
    {"key": "JOB_PERFORMANCE", "category": "JOBS_RECRUITMENT", "title": "Job Performance Report", "description": "Job views, applications and conversion rates."},
    {"key": "JOB_CATEGORY", "category": "JOBS_RECRUITMENT", "title": "Job Category Report", "description": "Industry, department and job category distribution."},
    {"key": "JOB_LOCATION", "category": "JOBS_RECRUITMENT", "title": "Location-wise Job Report", "description": "City-wise and state-wise job availability."},
    {"key": "JOB_APPLICATION", "category": "JOBS_RECRUITMENT", "title": "Application Report", "description": "Total applications and application status."},
    {"key": "JOB_INTERVIEW", "category": "JOBS_RECRUITMENT", "title": "Interview Report", "description": "Scheduled, completed and cancelled interviews."},
    {"key": "JOB_HIRING", "category": "JOBS_RECRUITMENT", "title": "Hiring Report", "description": "Total selections, offers and successful placements."},

    # 5. Revenue, Payments & Subscription Reports (9)
    {"key": "REV_SUMMARY", "category": "REVENUE_SUBSCRIPTIONS", "title": "Revenue Summary Report", "description": "Total earnings and revenue breakdown."},
    {"key": "REV_TRANSACTIONS", "category": "REVENUE_SUBSCRIPTIONS", "title": "Payment Transaction Report", "description": "Successful, failed and pending payments."},
    {"key": "REV_SUBSCRIPTIONS", "category": "REVENUE_SUBSCRIPTIONS", "title": "Subscription Report", "description": "Active, expired and cancelled subscriptions."},
    {"key": "REV_INVOICES", "category": "REVENUE_SUBSCRIPTIONS", "title": "Invoice Report", "description": "Generated invoices and GST details."},
    {"key": "REV_REFUNDS", "category": "REVENUE_SUBSCRIPTIONS", "title": "Refund Report", "description": "Refund requests, amounts and status."},
    {"key": "REV_JOB_CREDITS", "category": "REVENUE_SUBSCRIPTIONS", "title": "Job Credit Usage Report", "description": "Purchased, consumed and remaining job credits."},
    {"key": "REV_RESUME_CREDITS", "category": "REVENUE_SUBSCRIPTIONS", "title": "Resume Credit Usage Report", "description": "Purchased and consumed resume credits."},
    {"key": "REV_CONVERSION", "category": "REVENUE_SUBSCRIPTIONS", "title": "Free-to-Paid Conversion Report", "description": "Free employers converted into paid customers."},
    {"key": "REV_RENEWALS", "category": "REVENUE_SUBSCRIPTIONS", "title": "Subscription Renewal Report", "description": "Upcoming, completed and missed renewals."},

    # 6. AI & Resume Database Reports (6)
    {"key": "AI_MATCH_PERF", "category": "AI_RESUME_DB", "title": "AI Match Performance Report", "description": "Match scores, recommendations and candidate responses."},
    {"key": "AI_USAGE", "category": "AI_RESUME_DB", "title": "AI Usage Report", "description": "AI feature usage by candidates and employers."},
    {"key": "AI_RESUME_DB", "category": "AI_RESUME_DB", "title": "Resume Database Report", "description": "Total resumes and searchable candidate profiles."},
    {"key": "AI_RESUME_DOWNLOAD", "category": "AI_RESUME_DB", "title": "Resume Download Report", "description": "Employer-wise resume downloads."},
    {"key": "AI_RESUME_PROCESSING", "category": "AI_RESUME_DB", "title": "Resume Processing Report", "description": "Successful parsing, failed uploads and unreadable resumes."},
    {"key": "AI_COST", "category": "AI_RESUME_DB", "title": "AI Cost Report", "description": "API consumption, processing costs and usage."},

    # 7. Administration & Security Reports (8)
    {"key": "SEC_ADMIN_ACTIVITY", "category": "ADMIN_SECURITY", "title": "Admin Activity Report", "description": "Actions performed by administrators."},
    {"key": "SEC_TEAM_PERF", "category": "ADMIN_SECURITY", "title": "Team Performance Report", "description": "Internal employee productivity."},
    {"key": "SEC_SUPPORT_TICKETS", "category": "ADMIN_SECURITY", "title": "Support Ticket Report", "description": "Open, pending and resolved tickets."},
    {"key": "SEC_SUPPORT_PERF", "category": "ADMIN_SECURITY", "title": "Support Performance Report", "description": "Resolution time and SLA breaches."},
    {"key": "SEC_USER_ACCESS", "category": "ADMIN_SECURITY", "title": "User Access Report", "description": "Roles, permissions and login history."},
    {"key": "SEC_FRAUD_ABUSE", "category": "ADMIN_SECURITY", "title": "Fraud & Abuse Report", "description": "Suspicious employers, fake jobs and reported accounts."},
    {"key": "SEC_AUDIT_LOG", "category": "ADMIN_SECURITY", "title": "Audit Log Report", "description": "System changes and administrative actions."},
    {"key": "SEC_SYSTEM_ERROR", "category": "ADMIN_SECURITY", "title": "System Error Report", "description": "Technical errors and failed operations."},
]

REPORT_LOOKUP = {item["key"]: item for item in ADMIN_REPORT_CATALOG}


def _mask_email(email: str | None) -> str:
    if not email or "@" not in email:
        return "—"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}***@{domain}"
    return f"{local[:2]}***@{domain}"


def _mask_phone(phone: str | None) -> str:
    if not phone:
        return "—"
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 6:
        return "******"
    return f"{digits[:2]}******{digits[-2:]}"


def _resolve_admin_date_window(payload: AdminReportRequest) -> tuple[datetime | None, datetime | None, str]:
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    preset = payload.date_preset or "ALL"

    if preset == "TODAY":
        return today_start, now, "Today"
    if preset == "YESTERDAY":
        return today_start - timedelta(days=1), today_start, "Yesterday"
    if preset == "LAST_7_DAYS":
        return now - timedelta(days=7), now, "Last 7 Days"
    if preset == "LAST_30_DAYS":
        return now - timedelta(days=30), now, "Last 30 Days"
    if preset == "MONTHLY":
        return today_start.replace(day=1), now, "This Month"
    if preset == "YEARLY":
        return today_start.replace(month=1, day=1), now, "This Year"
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
        return start, end, f"{payload.date_from or 'Start'} to {payload.date_to or 'Now'}"
    return None, None, "All Time"


class AdminReportService:
    @staticmethod
    async def build_dataset(
        db: AsyncSession,
        admin_user: User,
        payload: AdminReportRequest,
    ) -> dict:
        meta = REPORT_LOOKUP.get(payload.report_key)
        if not meta:
            raise ResourceNotFoundError(f"Unknown report key: {payload.report_key}")

        # Enforce PII masking for non-SUPER_ADMIN staff even if mask_pii=False is requested
        admin_roles = {str(getattr(r, "name", r)).upper() for r in (getattr(admin_user, "roles", None) or [])}
        enforce_mask = payload.mask_pii or ("SUPER_ADMIN" not in admin_roles)

        now_utc = datetime.now(timezone.utc)
        now_label = now_utc.strftime("%d %b %Y, %H:%M UTC")
        date_from, date_to, date_label = _resolve_admin_date_window(payload)
        key = payload.report_key

        headers: list[str] = []
        rows: list[list[str]] = []
        summary_metrics: list[dict] = []

        # ------------------------------------------------------------------
        # 1. BUSINESS & GROWTH REPORTS
        # ------------------------------------------------------------------
        if key == "BIZ_PLATFORM_OVERVIEW":
            cand_cnt = (await db.execute(select(func.count(CandidateProfile.id)))).scalar_one()
            emp_cnt = (await db.execute(select(func.count(Company.id)).where(Company.account_type == "DIRECT_EMPLOYER"))).scalar_one()
            ag_cnt = (await db.execute(select(func.count(Company.id)).where(Company.account_type == "RECRUITMENT_AGENCY"))).scalar_one()
            job_cnt = (await db.execute(select(func.count(Job.id)).where(Job.status == "PUBLISHED"))).scalar_one()
            app_cnt = (await db.execute(select(func.count(JobApplication.id)))).scalar_one()
            hire_cnt = (await db.execute(select(func.count(JobApplication.id)).where(JobApplication.status == "HIRED"))).scalar_one()

            headers = ["Platform Metric", "Current Count", "Category", "Status"]
            rows = [
                ["Total Candidates", str(cand_cnt), "User Management", "ACTIVE"],
                ["Direct Employers", str(emp_cnt), "User Management", "ACTIVE"],
                ["Consultancies / Agencies", str(ag_cnt), "User Management", "ACTIVE"],
                ["Published Live Jobs", str(job_cnt), "Recruitment", "PUBLISHED"],
                ["Total Job Applications", str(app_cnt), "Recruitment", "ACTIVE"],
                ["Successful Hires", str(hire_cnt), "Recruitment", "HIRED"],
            ]
            summary_metrics = [
                {"label": "Total Candidates", "value": cand_cnt},
                {"label": "Total Organisations", "value": emp_cnt + ag_cnt},
                {"label": "Active Jobs", "value": job_cnt},
                {"label": "Total Applications", "value": app_cnt},
            ]

        elif key in ("BIZ_USER_GROWTH", "BIZ_USER_ENGAGEMENT"):
            stmt = select(User).order_by(User.created_at.desc()).limit(250)
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(User.account_status == payload.status)
            if date_from:
                stmt = stmt.where(User.created_at >= date_from)
            if date_to:
                stmt = stmt.where(User.created_at <= date_to)
            users = (await db.execute(stmt)).scalars().all()
            headers = ["User Email", "Phone", "Account Status", "Verified", "Registered On"]
            rows = [
                [
                    _mask_email(u.email) if enforce_mask else u.email,
                    _mask_phone(u.phone) if enforce_mask else (u.phone or "—"),
                    u.account_status,
                    "VERIFIED" if u.is_verified else "PENDING",
                    u.created_at.strftime("%d %b %Y") if u.created_at else "—",
                ]
                for u in users
            ]
            summary_metrics = [{"label": "Users Listed", "value": len(users)}]

        elif key in ("BIZ_WEBSITE_TRAFFIC", "BIZ_REVENUE", "BIZ_GROWTH_RETENTION"):
            total_views = (await db.execute(select(func.coalesce(func.sum(Job.views_count), 0)))).scalar_one()
            total_apps = (await db.execute(select(func.count(JobApplication.id)))).scalar_one()
            conv = f"{round((total_apps / total_views) * 100, 1)}%" if total_views > 0 else "0.0%"
            headers = ["KPI", "Value", "Period", "Notes"]
            rows = [
                ["Total Job Page Views", str(total_views), date_label, "Organic & Direct"],
                ["Total Applications Submitted", str(total_apps), date_label, "Verified Candidates"],
                ["View-to-Application Conversion", conv, date_label, "Platform Funnel"],
                ["Monthly Recurring Revenue (INR)", "₹0", date_label, "Billing module ready"],
            ]
            summary_metrics = [
                {"label": "Total Job Views", "value": total_views},
                {"label": "Conversion Rate", "value": conv},
            ]

        # ------------------------------------------------------------------
        # 2. EMPLOYER & CONSULTANCY REPORTS
        # ------------------------------------------------------------------
        elif key.startswith("EMP_"):
            stmt = select(Company).order_by(Company.created_at.desc()).limit(300)
            if key == "EMP_CONSULTANCY":
                stmt = stmt.where(Company.account_type == "RECRUITMENT_AGENCY")
            elif payload.account_type in ("DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"):
                stmt = stmt.where(Company.account_type == payload.account_type)
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(Company.verification_status == payload.status)
            if payload.location:
                stmt = stmt.where(Company.city.ilike(f"%{payload.location.strip()}%"))
            if date_from:
                stmt = stmt.where(Company.created_at >= date_from)
            if date_to:
                stmt = stmt.where(Company.created_at <= date_to)
            companies = (await db.execute(stmt)).scalars().all()

            if payload.industry:
                ind_q = payload.industry.strip().lower()
                companies = [c for c in companies if any(ind_q in i.lower() for i in (c.industries or []))]

            headers = ["Organisation", "Account Type", "City", "Industries", "Work Email", "Verification", "Profile Status", "Joined"]
            rows = [
                [
                    c.name,
                    "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                    c.city or "India",
                    ", ".join(c.industries or []) or "—",
                    _mask_email(c.work_email) if enforce_mask else (c.work_email or "—"),
                    c.verification_status,
                    c.profile_status,
                    c.created_at.strftime("%d %b %Y") if c.created_at else "—",
                ]
                for c in companies
            ]
            summary_metrics = [
                {"label": "Total Organisations", "value": len(companies)},
                {"label": "Verified", "value": sum(1 for c in companies if c.verification_status == "VERIFIED")},
                {"label": "Pending", "value": sum(1 for c in companies if c.verification_status == "PENDING")},
            ]

        # ------------------------------------------------------------------
        # 3. CANDIDATE REPORTS
        # ------------------------------------------------------------------
        elif key.startswith("CAND_"):
            stmt = (
                select(CandidateProfile)
                .options(selectinload(CandidateProfile.user), selectinload(CandidateProfile.skills))
                .order_by(CandidateProfile.created_at.desc())
                .limit(300)
            )
            if payload.location:
                stmt = stmt.where(CandidateProfile.current_city.ilike(f"%{payload.location.strip()}%"))
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(CandidateProfile.profile_status == payload.status)
            if date_from:
                stmt = stmt.where(CandidateProfile.created_at >= date_from)
            if date_to:
                stmt = stmt.where(CandidateProfile.created_at <= date_to)
            profiles = (await db.execute(stmt)).scalars().all()

            headers = ["Candidate Name", "Email", "City", "Track", "Completeness %", "CV Quality", "CV Match %", "Status"]
            rows = [
                [
                    p.full_name,
                    _mask_email(p.user.email if p.user else None) if enforce_mask else (p.user.email if p.user else "—"),
                    p.current_city or "—",
                    p.experience_mode,
                    f"{p.completeness_score}%",
                    f"{p.cv_quality_score}/10" if p.cv_quality_score is not None else "—",
                    f"{p.cv_match_score}%" if p.cv_match_score is not None else "—",
                    p.profile_status,
                ]
                for p in profiles
            ]
            summary_metrics = [
                {"label": "Candidates", "value": len(profiles)},
                {"label": "Active Profiles", "value": sum(1 for p in profiles if p.profile_status == "ACTIVE")},
                {"label": "With Resume", "value": sum(1 for p in profiles if p.cv_filename)},
            ]

        # ------------------------------------------------------------------
        # 4. JOBS & RECRUITMENT REPORTS
        # ------------------------------------------------------------------
        elif key in ("JOB_POSTING", "JOB_APPROVAL", "JOB_PERFORMANCE", "JOB_CATEGORY", "JOB_LOCATION"):
            stmt = select(Job).options(selectinload(Job.company)).order_by(Job.created_at.desc()).limit(300)
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(Job.status == payload.status)
            if payload.location:
                stmt = stmt.where(Job.job_location.ilike(f"%{payload.location.strip()}%"))
            if payload.industry:
                stmt = stmt.where(Job.department.ilike(f"%{payload.industry.strip()}%"))
            if date_from:
                stmt = stmt.where(Job.created_at >= date_from)
            if date_to:
                stmt = stmt.where(Job.created_at <= date_to)
            jobs = (await db.execute(stmt)).scalars().all()

            headers = ["Job Title", "Organisation", "Department", "Location", "Status", "Views", "Applications", "Conversion %"]
            rows = []
            for j in jobs:
                v = j.views_count or 0
                a = j.applications_count or 0
                conv = f"{round((a / v) * 100, 1)}%" if v > 0 else "0.0%"
                rows.append([
                    j.job_title,
                    j.company.name if j.company else "—",
                    j.department or "—",
                    j.job_location or j.workplace_type or "India",
                    j.status,
                    str(v),
                    str(a),
                    conv,
                ])
            summary_metrics = [
                {"label": "Total Jobs", "value": len(jobs)},
                {"label": "Published", "value": sum(1 for j in jobs if j.status == "PUBLISHED")},
                {"label": "Pending Approval", "value": sum(1 for j in jobs if j.status == "PENDING_REVIEW")},
            ]

        elif key in ("JOB_APPLICATION", "JOB_INTERVIEW", "JOB_HIRING"):
            stmt = (
                select(JobApplication)
                .options(
                    selectinload(JobApplication.job).selectinload(Job.company),
                    selectinload(JobApplication.candidate_profile).selectinload(CandidateProfile.user),
                )
                .order_by(JobApplication.applied_at.desc())
                .limit(300)
            )
            if key == "JOB_INTERVIEW":
                stmt = stmt.where(JobApplication.status == "INTERVIEW_SCHEDULED")
            elif key == "JOB_HIRING":
                stmt = stmt.where(JobApplication.status.in_(["OFFERED", "HIRED"]))
            elif payload.status and payload.status != "ALL":
                stmt = stmt.where(JobApplication.status == payload.status)
            if date_from:
                stmt = stmt.where(JobApplication.applied_at >= date_from)
            if date_to:
                stmt = stmt.where(JobApplication.applied_at <= date_to)
            apps = (await db.execute(stmt)).scalars().all()

            headers = ["Candidate", "Email", "Job Title", "Organisation", "Stage", "AI Match Score", "Applied Date"]
            rows = [
                [
                    a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                    _mask_email(a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else None)
                    if enforce_mask
                    else (a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else "—"),
                    a.job.job_title if a.job else "—",
                    a.job.company.name if (a.job and a.job.company) else "—",
                    a.status.replace("_", " "),
                    f"{a.ai_match_score}%",
                    a.applied_at.strftime("%d %b %Y") if a.applied_at else "—",
                ]
                for a in apps
            ]
            summary_metrics = [
                {"label": "Total Records", "value": len(apps)},
                {"label": "Hired", "value": sum(1 for a in apps if a.status == "HIRED")},
            ]

        # ------------------------------------------------------------------
        # 5. REVENUE, PAYMENTS & SUBSCRIPTION REPORTS
        # ------------------------------------------------------------------
        elif key.startswith("REV_"):
            companies = (await db.execute(select(Company).order_by(Company.created_at.desc()).limit(200))).scalars().all()
            headers = ["Organisation", "Account Type", "Plan", "Billing Status", "Amount (INR)", "Period"]
            rows = [
                [
                    c.name,
                    "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                    payload.plan if (payload.plan and payload.plan != "ALL") else "Free Forever",
                    "ACTIVE" if c.verification_status == "VERIFIED" else "PENDING",
                    "₹0",
                    date_label,
                ]
                for c in companies
            ]
            summary_metrics = [
                {"label": "Active Accounts", "value": len(companies)},
                {"label": "Paid Subscribers", "value": 0},
            ]

        # ------------------------------------------------------------------
        # 6. AI & RESUME DATABASE REPORTS
        # ------------------------------------------------------------------
        elif key.startswith("AI_"):
            apps = (
                await db.execute(
                    select(JobApplication)
                    .options(
                        selectinload(JobApplication.job).selectinload(Job.company),
                        selectinload(JobApplication.candidate_profile),
                    )
                    .order_by(JobApplication.ai_match_score.desc())
                    .limit(250)
                )
            ).scalars().all()
            headers = ["Candidate", "Role", "Organisation", "AI Match Score", "Resume File", "Status"]
            rows = [
                [
                    a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                    a.job.job_title if a.job else "—",
                    a.job.company.name if (a.job and a.job.company) else "—",
                    f"{a.ai_match_score}%",
                    a.cv_filename_snapshot or "—",
                    a.status.replace("_", " "),
                ]
                for a in apps
            ]
            avg_score = round(sum(a.ai_match_score for a in apps) / len(apps), 1) if apps else 0
            summary_metrics = [
                {"label": "Evaluated Matches", "value": len(apps)},
                {"label": "Avg AI Match Score", "value": f"{avg_score}%"},
            ]

        # ------------------------------------------------------------------
        # 7. ADMINISTRATION & SECURITY REPORTS
        # ------------------------------------------------------------------
        elif key in ("SEC_SUPPORT_TICKETS", "SEC_SUPPORT_PERF"):
            stmt = (
                select(SupportTicket)
                .options(selectinload(SupportTicket.requester), selectinload(SupportTicket.assignee))
                .order_by(SupportTicket.created_at.desc())
                .limit(250)
            )
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(SupportTicket.status == payload.status)
            if date_from:
                stmt = stmt.where(SupportTicket.created_at >= date_from)
            if date_to:
                stmt = stmt.where(SupportTicket.created_at <= date_to)
            tickets = (await db.execute(stmt)).scalars().all()

            headers = ["Ticket ID", "Subject", "Category", "Priority", "Status", "Requester", "Created On"]
            rows = [
                [
                    t.ticket_code,
                    t.subject,
                    t.category.replace("_", " "),
                    t.priority,
                    t.status.replace("_", " "),
                    _mask_email(t.requester.email if t.requester else None)
                    if enforce_mask
                    else (t.requester.email if t.requester else "—"),
                    t.created_at.strftime("%d %b %Y") if t.created_at else "—",
                ]
                for t in tickets
            ]
            summary_metrics = [
                {"label": "Total Tickets", "value": len(tickets)},
                {"label": "Resolved / Closed", "value": sum(1 for t in tickets if t.status in ("RESOLVED", "CLOSED"))},
            ]

        else:  # SEC_ADMIN_ACTIVITY, SEC_TEAM_PERF, SEC_USER_ACCESS, SEC_FRAUD_ABUSE, SEC_AUDIT_LOG, SEC_SYSTEM_ERROR
            stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(250)
            if date_from:
                stmt = stmt.where(AuditLog.created_at >= date_from)
            if date_to:
                stmt = stmt.where(AuditLog.created_at <= date_to)
            logs = (await db.execute(stmt)).scalars().all()

            actor_ids = {l.actor_user_id for l in logs if l.actor_user_id}
            actor_map: dict = {}
            if actor_ids:
                u_rows = (await db.execute(select(User.id, User.email).where(User.id.in_(actor_ids)))).all()
                actor_map = {uid: em for uid, em in u_rows}

            headers = ["Action", "Resource Type", "Performed By", "Timestamp (UTC)"]
            rows = [
                [
                    l.action.replace("_", " "),
                    l.resource_type,
                    actor_map.get(l.actor_user_id, "System") if l.actor_user_id else "System",
                    l.created_at.strftime("%d %b %Y, %H:%M") if l.created_at else "—",
                ]
                for l in logs
            ]
            summary_metrics = [{"label": "Audit Events", "value": len(logs)}]

        if not rows:
            rows = [["No records found for selected filters"] + ["—"] * (len(headers) - 1)]

        subtitle = f"Period: {date_label}  |  Records: {len(rows)}  |  Privacy Masking: {'ON' if enforce_mask else 'OFF'}  |  Generated: {now_label}"
        return {
            "report_key": key,
            "sheet_name": meta["title"][:30].replace(" ", "_"),
            "title": f"Works24 Super Admin — {meta['title']}",
            "subtitle": subtitle,
            "generated_at": now_label,
            "pii_masked": enforce_mask,
            "headers": headers,
            "rows": rows,
            "total_rows": len(rows),
            "summary_metrics": summary_metrics,
        }

    @staticmethod
    async def generate_and_log_export(
        db: AsyncSession,
        admin_user: User,
        payload: AdminReportRequest,
    ) -> tuple[bytes, str, str]:
        data = await AdminReportService.build_dataset(db, admin_user, payload)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        slug = data["sheet_name"]

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"REPORT_EXPORT:{payload.report_key}:{payload.format.upper()}",
            resource_type="ADMIN_REPORT",
            resource_id=None,
        )
        await db.commit()

        if payload.format == "xlsx":
            content = _build_colored_excel(
                data["sheet_name"], data["title"], data["subtitle"], data["headers"], data["rows"]
            )
            return (
                content,
                f"Works24_Admin_{slug}_{stamp}.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        if payload.format == "csv":
            return (
                _build_csv(data["headers"], data["rows"]),
                f"Works24_Admin_{slug}_{stamp}.csv",
                "text/csv; charset=utf-8",
            )
        content = _build_tabular_pdf(data["title"], data["subtitle"], data["headers"], data["rows"])
        return content, f"Works24_Admin_{slug}_{stamp}.pdf", "application/pdf"

    @staticmethod
    async def get_export_history(db: AsyncSession, limit: int = 50) -> list[dict]:
        stmt = (
            select(AuditLog, User.email)
            .outerjoin(User, User.id == AuditLog.actor_user_id)
            .where(AuditLog.resource_type == "ADMIN_REPORT")
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
        rows = (await db.execute(stmt)).all()
        history = []
        for log, email in rows:
            parts = log.action.split(":")
            r_key = parts[1] if len(parts) > 1 else log.action
            fmt = parts[2] if len(parts) > 2 else "XLSX"
            meta = REPORT_LOOKUP.get(r_key)
            history.append(
                {
                    "id": str(log.id),
                    "report_key": r_key,
                    "report_title": meta["title"] if meta else r_key,
                    "category": meta["category"] if meta else "ADMIN_SECURITY",
                    "format": fmt,
                    "exported_by": email or "Super Admin",
                    "exported_at": log.created_at,
                }
            )
        return history