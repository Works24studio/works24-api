from collections import defaultdict
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.admin.modules.reports.schemas import AdminReportRequest
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.reports.service import (
    _build_colored_excel,
    _build_csv,
    _build_tabular_pdf,
)
from app.shared.models.application import JobApplication
from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile
from app.shared.models.company import Company
from app.shared.models.job import Job
from app.shared.models.rbac import Role, UserRoleAssignment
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
    {"key": "CAND_REGISTRATION", "category": "CANDIDATE", "title": "Candidate Registration Report", "description": "Total and newly registered candidates with full contact details."},
    {"key": "CAND_PROFILE", "category": "CANDIDATE", "title": "Candidate Profile Report", "description": "Education, experience, skills, expected CTC and location."},
    {"key": "CAND_COMPLETION", "category": "CANDIDATE", "title": "Profile Completion Report", "description": "Complete and incomplete profiles breakdown."},
    {"key": "CAND_ACTIVITY", "category": "CANDIDATE", "title": "Candidate Activity Report", "description": "Active candidates, applications and hiring progress."},
    {"key": "CAND_RESUME_QUALITY", "category": "CANDIDATE", "title": "Resume Quality Report", "description": "CV quality scores, match scores and resume filenames."},
    {"key": "CAND_HIRING", "category": "CANDIDATE", "title": "Candidate Hiring Report", "description": "Selected, offered, hired and joined candidates."},

    # 4. Jobs & Recruitment Reports (8)
    {"key": "JOB_POSTING", "category": "JOBS_RECRUITMENT", "title": "Job Posting Report", "description": "Published, draft, paused, closed and expired jobs."},
    {"key": "JOB_APPROVAL", "category": "JOBS_RECRUITMENT", "title": "Job Approval Report", "description": "Approved, pending and rejected jobs with review notes."},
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
    {"key": "AI_MATCH_PERF", "category": "AI_RESUME_DB", "title": "AI Match Performance Report", "description": "Match scores, matched skills, skill gaps and summaries."},
    {"key": "AI_USAGE", "category": "AI_RESUME_DB", "title": "AI Usage Report", "description": "AI feature usage by candidates and employers."},
    {"key": "AI_RESUME_DB", "category": "AI_RESUME_DB", "title": "Resume Database Report", "description": "Total resumes and searchable candidate profiles."},
    {"key": "AI_RESUME_DOWNLOAD", "category": "AI_RESUME_DB", "title": "Resume Download Report", "description": "Employer-wise resume downloads and view timestamps."},
    {"key": "AI_RESUME_PROCESSING", "category": "AI_RESUME_DB", "title": "Resume Processing Report", "description": "Successful parsing, failed uploads and unreadable resumes."},
    {"key": "AI_COST", "category": "AI_RESUME_DB", "title": "AI Cost Report", "description": "API consumption, processing costs and usage."},

    # 7. Administration & Security Reports (8)
    {"key": "SEC_ADMIN_ACTIVITY", "category": "ADMIN_SECURITY", "title": "Admin Activity Report", "description": "Actions performed by administrators."},
    {"key": "SEC_TEAM_PERF", "category": "ADMIN_SECURITY", "title": "Team Performance Report", "description": "Internal employee productivity."},
    {"key": "SEC_SUPPORT_TICKETS", "category": "ADMIN_SECURITY", "title": "Support Ticket Report", "description": "Open, pending and resolved tickets."},
    {"key": "SEC_SUPPORT_PERF", "category": "ADMIN_SECURITY", "title": "Support Performance Report", "description": "Resolution time and SLA breaches."},
    {"key": "SEC_USER_ACCESS", "category": "ADMIN_SECURITY", "title": "User Access Report", "description": "Roles, permissions and account statuses."},
    {"key": "SEC_FRAUD_ABUSE", "category": "ADMIN_SECURITY", "title": "Fraud & Abuse Report", "description": "Suspended accounts, rejected employers and rejected jobs."},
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


def _fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%d %b %Y, %I:%M %p")


def _fmt_date(dt: datetime | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%d %b %Y")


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
    async def _get_admin_roles(db: AsyncSession, admin_user: User) -> set[str]:
        rows = (
            await db.execute(
                select(Role.name)
                .join(UserRoleAssignment, UserRoleAssignment.role_id == Role.id)
                .where(UserRoleAssignment.user_id == admin_user.id)
            )
        ).scalars().all()
        return {str(r).upper() for r in rows}

    @staticmethod
    async def build_dataset(
        db: AsyncSession,
        admin_user: User,
        payload: AdminReportRequest,
    ) -> dict:
        meta = REPORT_LOOKUP.get(payload.report_key)
        if not meta:
            raise ResourceNotFoundError(f"Unknown report key: {payload.report_key}")

        admin_roles = await AdminReportService._get_admin_roles(db, admin_user)
        is_super_admin = "SUPER_ADMIN" in admin_roles
        enforce_mask = bool(payload.mask_pii) if is_super_admin else True

        now_utc = datetime.now(timezone.utc)
        now_label = now_utc.strftime("%d %b %Y, %H:%M UTC")
        date_from, date_to, date_label = _resolve_admin_date_window(payload)
        key = payload.report_key

        headers: list[str] = []
        rows: list[list[str]] = []
        summary_metrics: list[dict] = []

        def fmt_email(val: str | None) -> str:
            return _mask_email(val) if enforce_mask else (val or "—")

        def fmt_phone(val: str | None) -> str:
            return _mask_phone(val) if enforce_mask else (val or "—")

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
            ticket_cnt = (await db.execute(select(func.count(SupportTicket.id)))).scalar_one()

            headers = ["Platform Metric", "Category", "Total Count", "Status"]
            rows = [
                ["Total Registered Candidates", "User Management", str(cand_cnt), "ACTIVE"],
                ["Direct Employers", "User Management", str(emp_cnt), "ACTIVE"],
                ["Consultancies / Agencies", "User Management", str(ag_cnt), "ACTIVE"],
                ["Published Live Jobs", "Recruitment", str(job_cnt), "PUBLISHED"],
                ["Total Job Applications", "Recruitment", str(app_cnt), "ACTIVE"],
                ["Successful Hires", "Recruitment", str(hire_cnt), "HIRED"],
                ["Support Tickets Logged", "Administration", str(ticket_cnt), "ACTIVE"],
            ]
            summary_metrics = [
                {"label": "Total Candidates", "value": cand_cnt},
                {"label": "Total Organisations", "value": emp_cnt + ag_cnt},
                {"label": "Active Jobs", "value": job_cnt},
                {"label": "Total Applications", "value": app_cnt},
            ]

        elif key in ("BIZ_USER_GROWTH", "BIZ_USER_ENGAGEMENT"):
            stmt = (
                select(User)
                .options(selectinload(User.candidate_profile))
                .order_by(User.created_at.desc())
                .limit(1000)
            )
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(User.account_status == payload.status)
            if date_from:
                stmt = stmt.where(User.created_at >= date_from)
            if date_to:
                stmt = stmt.where(User.created_at <= date_to)
            users = (await db.execute(stmt)).scalars().all()

            u_ids = [u.id for u in users]
            roles_map: dict = {}
            if u_ids:
                r_rows = (
                    await db.execute(
                        select(UserRoleAssignment.user_id, Role.name)
                        .join(Role, Role.id == UserRoleAssignment.role_id)
                        .where(UserRoleAssignment.user_id.in_(u_ids))
                    )
                ).all()
                for uid, rname in r_rows:
                    roles_map.setdefault(uid, set()).add(rname)

            headers = ["Full Name", "Email", "Phone", "Roles", "Account Status", "Email Verified", "Registered Date"]
            rows = [
                [
                    u.candidate_profile.full_name if u.candidate_profile else u.email.split("@")[0],
                    fmt_email(u.email),
                    fmt_phone(u.phone),
                    ", ".join(sorted(roles_map.get(u.id, {"USER"}))),
                    u.account_status,
                    "VERIFIED" if u.is_verified else "PENDING",
                    _fmt_dt(u.created_at),
                ]
                for u in users
            ]
            summary_metrics = [{"label": "Users Listed", "value": len(users)}]

        elif key in ("BIZ_WEBSITE_TRAFFIC", "BIZ_REVENUE", "BIZ_GROWTH_RETENTION"):
            total_views = (await db.execute(select(func.coalesce(func.sum(Job.views_count), 0)))).scalar_one()
            total_apps = (await db.execute(select(func.count(JobApplication.id)))).scalar_one()
            total_users = (await db.execute(select(func.count(User.id)))).scalar_one()
            conv = f"{round((total_apps / total_views) * 100, 1)}%" if total_views > 0 else "0.0%"
            headers = ["Business Metric", "Value", "Period", "Details"]
            rows = [
                ["Total Registered Users", str(total_users), date_label, "Candidates, Employers & Staff"],
                ["Total Job Page Views", str(total_views), date_label, "All Published & Historical Jobs"],
                ["Total Applications Submitted", str(total_apps), date_label, "Verified Candidate Applications"],
                ["View-to-Application Conversion", conv, date_label, "Platform Funnel Efficiency"],
                ["Monthly Recurring Revenue (INR)", "₹0", date_label, "Subscription Billing Ready"],
            ]
            summary_metrics = [
                {"label": "Total Job Views", "value": total_views},
                {"label": "Conversion Rate", "value": conv},
            ]

        # ------------------------------------------------------------------
        # 2. EMPLOYER & CONSULTANCY REPORTS
        # ------------------------------------------------------------------
        elif key.startswith("EMP_"):
            stmt = (
                select(Company)
                .options(selectinload(Company.members), selectinload(Company.clients))
                .order_by(Company.created_at.desc())
                .limit(1000)
            )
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

            comp_ids = [c.id for c in companies]
            jobs_by_comp: dict = {}
            apps_by_comp: dict = {}
            hired_by_comp: dict = {}
            if comp_ids:
                j_rows = (await db.execute(select(Job.company_id, func.count(Job.id)).where(Job.company_id.in_(comp_ids)).group_by(Job.company_id))).all()
                jobs_by_comp = {cid: cnt for cid, cnt in j_rows}
                a_rows = (await db.execute(select(JobApplication.company_id, func.count(JobApplication.id)).where(JobApplication.company_id.in_(comp_ids)).group_by(JobApplication.company_id))).all()
                apps_by_comp = {cid: cnt for cid, cnt in a_rows}
                h_rows = (await db.execute(select(JobApplication.company_id, func.count(JobApplication.id)).where(JobApplication.company_id.in_(comp_ids), JobApplication.status == "HIRED").group_by(JobApplication.company_id))).all()
                hired_by_comp = {cid: cnt for cid, cnt in h_rows}

            if key == "EMP_VERIFICATION":
                headers = ["Organisation", "Account Type", "Representative", "Work Email", "Mobile", "Email Verified", "Authorized", "Verification Status", "Rejection Reason", "Registered Date"]
                rows = [
                    [
                        c.name,
                        "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                        c.representative_name or "—",
                        fmt_email(c.work_email),
                        fmt_phone(c.mobile_number),
                        "VERIFIED" if c.work_email_verified else "UNVERIFIED",
                        "YES" if c.is_authorized else "NO",
                        c.verification_status,
                        c.rejection_reason or "—",
                        _fmt_date(c.created_at),
                    ]
                    for c in companies
                ]
            elif key in ("EMP_ACTIVITY", "EMP_PERFORMANCE"):
                headers = ["Organisation", "Account Type", "City", "Work Email", "Jobs Posted", "Total Applications", "Hired", "Team Size", "Clients", "Verification"]
                rows = [
                    [
                        c.name,
                        "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                        c.city or "India",
                        fmt_email(c.work_email),
                        str(jobs_by_comp.get(c.id, 0)),
                        str(apps_by_comp.get(c.id, 0)),
                        str(hired_by_comp.get(c.id, 0)),
                        str(len(c.members or [])),
                        str(len(c.clients or [])),
                        c.verification_status,
                    ]
                    for c in companies
                ]
            elif key == "EMP_SUBSCRIPTION":
                headers = ["Organisation", "Account Type", "Work Email", "Mobile", "Active Plan", "Jobs Posted", "Billing Status", "Joined Date"]
                rows = [
                    [
                        c.name,
                        "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                        fmt_email(c.work_email),
                        fmt_phone(c.mobile_number),
                        "Free Forever",
                        str(jobs_by_comp.get(c.id, 0)),
                        "ACTIVE" if c.verification_status == "VERIFIED" else "PENDING",
                        _fmt_date(c.created_at),
                    ]
                    for c in companies
                ]
            else:
                headers = ["Organisation", "Account Type", "Representative", "Designation", "Work Email", "Mobile", "Alt Phone", "City", "Industries", "Website", "Verification", "Profile Status", "Registered Date"]
                rows = [
                    [
                        c.name,
                        "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                        c.representative_name or "—",
                        c.representative_job_title or "—",
                        fmt_email(c.work_email),
                        fmt_phone(c.mobile_number),
                        fmt_phone(c.alternate_contact_number),
                        c.city or "India",
                        ", ".join(c.industries or []) or "—",
                        c.website or "—",
                        c.verification_status,
                        c.profile_status,
                        _fmt_date(c.created_at),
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
                .options(
                    selectinload(CandidateProfile.user),
                    selectinload(CandidateProfile.skills),
                    selectinload(CandidateProfile.educations),
                    selectinload(CandidateProfile.experiences),
                )
                .order_by(CandidateProfile.created_at.desc())
                .limit(1000)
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

            prof_ids = [p.id for p in profiles]
            apps_by_prof: dict = {}
            shortlisted_by_prof: dict = {}
            hired_by_prof: dict = {}
            if prof_ids:
                a_rows = (
                    await db.execute(
                        select(JobApplication.candidate_profile_id, func.count(JobApplication.id))
                        .where(JobApplication.candidate_profile_id.in_(prof_ids))
                        .group_by(JobApplication.candidate_profile_id)
                    )
                ).all()
                apps_by_prof = {pid: cnt for pid, cnt in a_rows}

                s_rows = (
                    await db.execute(
                        select(JobApplication.candidate_profile_id, func.count(JobApplication.id))
                        .where(
                            JobApplication.candidate_profile_id.in_(prof_ids),
                            JobApplication.status.in_(["SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED"]),
                        )
                        .group_by(JobApplication.candidate_profile_id)
                    )
                ).all()
                shortlisted_by_prof = {pid: cnt for pid, cnt in s_rows}

                h_rows = (
                    await db.execute(
                        select(JobApplication.candidate_profile_id, func.count(JobApplication.id))
                        .where(
                            JobApplication.candidate_profile_id.in_(prof_ids),
                            JobApplication.status == "HIRED",
                        )
                        .group_by(JobApplication.candidate_profile_id)
                    )
                ).all()
                hired_by_prof = {pid: cnt for pid, cnt in h_rows}

            if key == "CAND_REGISTRATION":
                headers = [
                    "Candidate Name",
                    "Email",
                    "Phone",
                    "Current City",
                    "Track",
                    "Employment Status",
                    "Completeness %",
                    "Resume Uploaded",
                    "Applications",
                    "Profile Status",
                    "Registered Date",
                ]
                rows = [
                    [
                        p.full_name,
                        fmt_email(p.user.email if p.user else None),
                        fmt_phone(p.user.phone if p.user else None),
                        p.current_city or "—",
                        p.experience_mode,
                        (p.current_employment_status or "—").replace("_", " "),
                        f"{p.completeness_score}%",
                        p.cv_filename or "Not Uploaded",
                        str(apps_by_prof.get(p.id, 0)),
                        p.profile_status,
                        _fmt_dt(p.created_at),
                    ]
                    for p in profiles
                ]
            elif key == "CAND_PROFILE":
                headers = [
                    "Candidate Name",
                    "Email",
                    "Phone",
                    "City",
                    "Headline",
                    "Experience",
                    "Highest Qualification",
                    "Skills",
                    "Preferred Roles",
                    "Work Mode",
                    "Notice Period",
                    "LinkedIn",
                    "Status",
                ]
                rows = []
                for p in profiles:
                    exp_m = p.total_experience_months or 0
                    exp_str = f"{exp_m // 12}y {exp_m % 12}m" if exp_m > 0 else "Fresher"
                    qual = p.educations[0].qualification if p.educations else "—"
                    skills = ", ".join(s.canonical_name for s in (p.skills or [])[:8]) or "—"
                    pref_roles = ", ".join((p.preferred_job_roles or [])[:4]) or "—"
                    notice = "Immediate" if p.notice_period_days == 0 else (f"{p.notice_period_days} Days" if p.notice_period_days is not None else "—")
                    rows.append([
                        p.full_name,
                        fmt_email(p.user.email if p.user else None),
                        fmt_phone(p.user.phone if p.user else None),
                        p.current_city or "—",
                        p.headline or "—",
                        exp_str,
                        qual,
                        skills,
                        pref_roles,
                        p.work_mode or "—",
                        notice,
                        p.linkedin_url or "—",
                        p.profile_status,
                    ])
            elif key == "CAND_COMPLETION":
                headers = [
                    "Candidate Name",
                    "Email",
                    "Phone",
                    "Completeness %",
                    "Photo Added",
                    "Resume Added",
                    "Skills Count",
                    "Education Count",
                    "Experience Count",
                    "Profile Status",
                    "Last Updated",
                ]
                rows = [
                    [
                        p.full_name,
                        fmt_email(p.user.email if p.user else None),
                        fmt_phone(p.user.phone if p.user else None),
                        f"{p.completeness_score}%",
                        "YES" if p.photo_url else "NO",
                        "YES" if p.cv_filename else "NO",
                        str(len(p.skills or [])),
                        str(len(p.educations or [])),
                        str(len(p.experiences or [])),
                        p.profile_status,
                        _fmt_dt(p.profile_updated_at),
                    ]
                    for p in profiles
                ]
            elif key == "CAND_ACTIVITY":
                headers = [
                    "Candidate Name",
                    "Email",
                    "City",
                    "Total Applications",
                    "Shortlisted+",
                    "Hired",
                    "Profile Updated",
                    "Status",
                ]
                rows = [
                    [
                        p.full_name,
                        fmt_email(p.user.email if p.user else None),
                        p.current_city or "—",
                        str(apps_by_prof.get(p.id, 0)),
                        str(shortlisted_by_prof.get(p.id, 0)),
                        str(hired_by_prof.get(p.id, 0)),
                        _fmt_dt(p.profile_updated_at),
                        p.profile_status,
                    ]
                    for p in profiles
                ]
            elif key == "CAND_RESUME_QUALITY":
                headers = [
                    "Candidate Name",
                    "Email",
                    "Phone",
                    "City",
                    "Resume Filename",
                    "CV Quality Score",
                    "CV Match %",
                    "Completeness %",
                    "Uploaded Date",
                    "Status",
                ]
                rows = [
                    [
                        p.full_name,
                        fmt_email(p.user.email if p.user else None),
                        fmt_phone(p.user.phone if p.user else None),
                        p.current_city or "—",
                        p.cv_filename or "Not Uploaded",
                        f"{p.cv_quality_score}/10" if p.cv_quality_score is not None else "—",
                        f"{p.cv_match_score}%" if p.cv_match_score is not None else "—",
                        f"{p.completeness_score}%",
                        _fmt_date(p.cv_uploaded_at),
                        p.profile_status,
                    ]
                    for p in profiles
                ]
            else:  # CAND_HIRING
                hired_apps = (
                    await db.execute(
                        select(JobApplication)
                        .options(
                            selectinload(JobApplication.job).selectinload(Job.company),
                            selectinload(JobApplication.candidate_profile).selectinload(CandidateProfile.user),
                        )
                        .where(JobApplication.status.in_(["OFFERED", "HIRED"]))
                        .order_by(JobApplication.updated_at.desc())
                        .limit(1000)
                    )
                ).scalars().all()
                headers = [
                    "Candidate Name",
                    "Email",
                    "Phone",
                    "Job Title",
                    "Organisation",
                    "Hiring Status",
                    "Expected CTC (LPA)",
                    "Notice Period",
                    "Applied Date",
                    "Updated Date",
                ]
                rows = [
                    [
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        fmt_email(a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else None),
                        fmt_phone(a.candidate_profile.user.phone if (a.candidate_profile and a.candidate_profile.user) else None),
                        a.job.job_title if a.job else "—",
                        a.job.company.name if (a.job and a.job.company) else "—",
                        a.status,
                        str(a.expected_ctc_lpa) if a.expected_ctc_lpa is not None else "—",
                        "Immediate" if a.notice_period_days == 0 else (f"{a.notice_period_days} Days" if a.notice_period_days is not None else "—"),
                        _fmt_date(a.applied_at),
                        _fmt_date(a.updated_at),
                    ]
                    for a in hired_apps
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
            stmt = select(Job).options(selectinload(Job.company)).order_by(Job.created_at.desc()).limit(1000)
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

            if key == "JOB_APPROVAL":
                headers = ["Job Title", "Organisation", "Department", "Location", "Salary (LPA)", "Approval Status", "Moderation Notes", "Reviewed At", "Created Date"]
                rows = [
                    [
                        j.job_title,
                        j.company.name if j.company else "—",
                        j.department or "—",
                        j.job_location or j.workplace_type or "India",
                        f"₹{j.salary_min_lpa}–{j.salary_max_lpa}" if (j.salary_min_lpa is not None and j.salary_max_lpa is not None) else "—",
                        j.status,
                        j.moderation_notes or "—",
                        _fmt_dt(j.reviewed_at),
                        _fmt_date(j.created_at),
                    ]
                    for j in jobs
                ]
            elif key == "JOB_CATEGORY":
                grouped: dict[str, dict] = defaultdict(lambda: {"total": 0, "live": 0, "views": 0, "apps": 0})
                for j in jobs:
                    dept = j.department or "General / Uncategorized"
                    grouped[dept]["total"] += 1
                    if j.status == "PUBLISHED":
                        grouped[dept]["live"] += 1
                    grouped[dept]["views"] += j.views_count or 0
                    grouped[dept]["apps"] += j.applications_count or 0
                headers = ["Department / Category", "Total Jobs", "Published Jobs", "Total Views", "Total Applications", "Conversion %"]
                rows = [
                    [
                        dept,
                        str(st["total"]),
                        str(st["live"]),
                        str(st["views"]),
                        str(st["apps"]),
                        f"{round((st['apps'] / st['views']) * 100, 1)}%" if st["views"] > 0 else "0.0%",
                    ]
                    for dept, st in sorted(grouped.items(), key=lambda x: x[1]["total"], reverse=True)
                ]
            elif key == "JOB_LOCATION":
                grouped_loc: dict[str, dict] = defaultdict(lambda: {"total": 0, "live": 0, "openings": 0, "views": 0, "apps": 0})
                for j in jobs:
                    loc = j.job_location or j.workplace_type or "Remote / Pan-India"
                    grouped_loc[loc]["total"] += 1
                    if j.status == "PUBLISHED":
                        grouped_loc[loc]["live"] += 1
                    grouped_loc[loc]["openings"] += j.number_of_openings or 1
                    grouped_loc[loc]["views"] += j.views_count or 0
                    grouped_loc[loc]["apps"] += j.applications_count or 0
                headers = ["City / Location", "Total Jobs", "Published Jobs", "Total Openings", "Total Views", "Total Applications"]
                rows = [
                    [
                        loc,
                        str(st["total"]),
                        str(st["live"]),
                        str(st["openings"]),
                        str(st["views"]),
                        str(st["apps"]),
                    ]
                    for loc, st in sorted(grouped_loc.items(), key=lambda x: x[1]["total"], reverse=True)
                ]
            else:
                headers = ["Job Title", "Organisation", "Department", "Employment", "Location", "Salary (LPA)", "Openings", "Status", "Views", "Applications", "Conversion %", "Created Date"]
                rows = []
                for j in jobs:
                    v = j.views_count or 0
                    a = j.applications_count or 0
                    conv = f"{round((a / v) * 100, 1)}%" if v > 0 else "0.0%"
                    sal = f"₹{j.salary_min_lpa}–{j.salary_max_lpa}" if (j.salary_min_lpa is not None and j.salary_max_lpa is not None) else "—"
                    rows.append([
                        j.job_title,
                        j.company.name if j.company else "—",
                        j.department or "—",
                        j.employment_type or "FULL_TIME",
                        j.job_location or j.workplace_type or "India",
                        sal,
                        str(j.number_of_openings or 1),
                        j.status,
                        str(v),
                        str(a),
                        conv,
                        _fmt_date(j.created_at),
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
                .limit(1000)
            )
            if key == "JOB_INTERVIEW":
                stmt = stmt.where(
                    (JobApplication.status == "INTERVIEW_SCHEDULED")
                    | (JobApplication.interview_scheduled_at.is_not(None))
                )
            elif key == "JOB_HIRING":
                stmt = stmt.where(JobApplication.status.in_(["OFFERED", "HIRED"]))
            elif payload.status and payload.status != "ALL":
                stmt = stmt.where(JobApplication.status == payload.status)
            if date_from:
                stmt = stmt.where(JobApplication.applied_at >= date_from)
            if date_to:
                stmt = stmt.where(JobApplication.applied_at <= date_to)
            apps = (await db.execute(stmt)).scalars().all()

            if key == "JOB_INTERVIEW":
                headers = ["Candidate", "Email", "Phone", "Job Title", "Organisation", "Interview Status", "Scheduled For", "Mode", "Interviewer", "Meeting Link / Venue"]
                rows = []
                for a in apps:
                    d = a.interview_details_json or {}
                    i_status = "COMPLETED" if a.status in ("OFFERED", "HIRED") else ("CANCELLED" if a.status in ("REJECTED", "WITHDRAWN") else "SCHEDULED")
                    rows.append([
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        fmt_email(a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else None),
                        fmt_phone(a.candidate_profile.user.phone if (a.candidate_profile and a.candidate_profile.user) else None),
                        a.job.job_title if a.job else "—",
                        a.job.company.name if (a.job and a.job.company) else "—",
                        i_status,
                        str(d.get("scheduled_for") or _fmt_dt(a.interview_scheduled_at)),
                        str(d.get("mode") or "—"),
                        str(d.get("interviewer_name") or "—"),
                        str(d.get("meeting_link_or_address") or "—"),
                    ])
            else:
                headers = ["Candidate", "Email", "Phone", "Job Title", "Organisation", "Stage", "AI Match Score", "Expected CTC (LPA)", "Notice Period", "Applied Date"]
                rows = [
                    [
                        a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                        fmt_email(a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else None),
                        fmt_phone(a.candidate_profile.user.phone if (a.candidate_profile and a.candidate_profile.user) else None),
                        a.job.job_title if a.job else "—",
                        a.job.company.name if (a.job and a.job.company) else "—",
                        a.status.replace("_", " "),
                        f"{a.ai_match_score}%",
                        str(a.expected_ctc_lpa) if a.expected_ctc_lpa is not None else "—",
                        "Immediate" if a.notice_period_days == 0 else (f"{a.notice_period_days} Days" if a.notice_period_days is not None else "—"),
                        _fmt_date(a.applied_at),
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
            companies = (await db.execute(select(Company).order_by(Company.created_at.desc()).limit(500))).scalars().all()
            headers = ["Organisation", "Account Type", "Work Email", "Mobile", "Plan", "Billing Status", "Amount (INR)", "Period"]
            rows = [
                [
                    c.name,
                    "Consultancy" if c.account_type == "RECRUITMENT_AGENCY" else "Direct Employer",
                    fmt_email(c.work_email),
                    fmt_phone(c.mobile_number),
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
        elif key in ("AI_RESUME_DB", "AI_RESUME_PROCESSING", "AI_USAGE"):
            profiles = (
                await db.execute(
                    select(CandidateProfile)
                    .options(selectinload(CandidateProfile.user))
                    .order_by(CandidateProfile.cv_uploaded_at.desc().nullslast())
                    .limit(1000)
                )
            ).scalars().all()
            headers = ["Candidate Name", "Email", "Phone", "City", "Resume Filename", "Parsing Status", "CV Quality", "CV Match %", "Completeness %", "Uploaded Date"]
            rows = [
                [
                    p.full_name,
                    fmt_email(p.user.email if p.user else None),
                    fmt_phone(p.user.phone if p.user else None),
                    p.current_city or "—",
                    p.cv_filename or "No Resume Uploaded",
                    "PARSED" if p.cv_quality_score is not None else ("UPLOADED" if p.cv_filename else "MISSING"),
                    f"{p.cv_quality_score}/10" if p.cv_quality_score is not None else "—",
                    f"{p.cv_match_score}%" if p.cv_match_score is not None else "—",
                    f"{p.completeness_score}%",
                    _fmt_dt(p.cv_uploaded_at),
                ]
                for p in profiles
            ]
            summary_metrics = [
                {"label": "Total Profiles", "value": len(profiles)},
                {"label": "Resumes Uploaded", "value": sum(1 for p in profiles if p.cv_filename)},
                {"label": "Parsed & Scored", "value": sum(1 for p in profiles if p.cv_quality_score is not None)},
            ]

        elif key == "AI_RESUME_DOWNLOAD":
            viewed_apps = (
                await db.execute(
                    select(JobApplication)
                    .options(
                        selectinload(JobApplication.job).selectinload(Job.company),
                        selectinload(JobApplication.candidate_profile).selectinload(CandidateProfile.user),
                    )
                    .where(JobApplication.viewed_at.is_not(None))
                    .order_by(JobApplication.viewed_at.desc())
                    .limit(1000)
                )
            ).scalars().all()
            headers = ["Candidate Name", "Email", "Role Applied", "Organisation", "Resume File", "Accessed / Viewed At", "Current Stage"]
            rows = [
                [
                    a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                    fmt_email(a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else None),
                    a.job.job_title if a.job else "—",
                    a.job.company.name if (a.job and a.job.company) else "—",
                    a.cv_filename_snapshot or "—",
                    _fmt_dt(a.viewed_at),
                    a.status.replace("_", " "),
                ]
                for a in viewed_apps
            ]
            summary_metrics = [{"label": "Total Resume Views / Downloads", "value": len(viewed_apps)}]

        elif key.startswith("AI_"):
            apps = (
                await db.execute(
                    select(JobApplication)
                    .options(
                        selectinload(JobApplication.job).selectinload(Job.company),
                        selectinload(JobApplication.candidate_profile).selectinload(CandidateProfile.user),
                    )
                    .order_by(JobApplication.ai_match_score.desc())
                    .limit(1000)
                )
            ).scalars().all()
            headers = ["Candidate", "Email", "Role", "Organisation", "AI Match Score", "Matched Skills", "Missing Skills", "AI Match Summary", "Stage"]
            rows = []
            for a in apps:
                sg = a.skill_gap_snapshot or {}
                matched = ", ".join(sg.get("matched_skills") or []) or "—"
                missing = ", ".join(sg.get("missing_skills") or []) or "—"
                rows.append([
                    a.candidate_profile.full_name if a.candidate_profile else "Candidate",
                    fmt_email(a.candidate_profile.user.email if (a.candidate_profile and a.candidate_profile.user) else None),
                    a.job.job_title if a.job else "—",
                    a.job.company.name if (a.job and a.job.company) else "—",
                    f"{a.ai_match_score}%",
                    matched,
                    missing,
                    a.ai_match_summary or "—",
                    a.status.replace("_", " "),
                ])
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
                .limit(1000)
            )
            if payload.status and payload.status != "ALL":
                stmt = stmt.where(SupportTicket.status == payload.status)
            if date_from:
                stmt = stmt.where(SupportTicket.created_at >= date_from)
            if date_to:
                stmt = stmt.where(SupportTicket.created_at <= date_to)
            tickets = (await db.execute(stmt)).scalars().all()

            headers = ["Ticket ID", "Subject", "Category", "Priority", "Status", "Requester Email", "Assigned To", "First Response", "Resolved At", "CSAT", "Created On"]
            rows = [
                [
                    t.ticket_code,
                    t.subject,
                    t.category.replace("_", " "),
                    t.priority,
                    t.status.replace("_", " "),
                    fmt_email(t.requester.email if t.requester else None),
                    t.assignee.email if t.assignee else "Unassigned",
                    _fmt_dt(t.first_response_at),
                    _fmt_dt(t.resolved_at),
                    f"{t.csat_rating}/5" if t.csat_rating else "—",
                    _fmt_dt(t.created_at),
                ]
                for t in tickets
            ]
            summary_metrics = [
                {"label": "Total Tickets", "value": len(tickets)},
                {"label": "Resolved / Closed", "value": sum(1 for t in tickets if t.status in ("RESOLVED", "CLOSED"))},
            ]

        elif key == "SEC_USER_ACCESS":
            users = (await db.execute(select(User).order_by(User.created_at.desc()).limit(1000))).scalars().all()
            u_ids = [u.id for u in users]
            roles_map: dict = {}
            if u_ids:
                r_rows = (
                    await db.execute(
                        select(UserRoleAssignment.user_id, Role.name)
                        .join(Role, Role.id == UserRoleAssignment.role_id)
                        .where(UserRoleAssignment.user_id.in_(u_ids))
                    )
                ).all()
                for uid, rname in r_rows:
                    roles_map.setdefault(uid, set()).add(rname)

            headers = ["Email", "Phone", "Assigned Roles", "Account Status", "Email Verified", "Registered Date"]
            rows = [
                [
                    fmt_email(u.email),
                    fmt_phone(u.phone),
                    ", ".join(sorted(roles_map.get(u.id, {"USER"}))),
                    u.account_status,
                    "VERIFIED" if u.is_verified else "PENDING",
                    _fmt_dt(u.created_at),
                ]
                for u in users
            ]
            summary_metrics = [{"label": "Total Accounts", "value": len(users)}]

        elif key == "SEC_FRAUD_ABUSE":
            sus_users = (await db.execute(select(User).where(User.account_status == "SUSPENDED").limit(300))).scalars().all()
            rej_comps = (await db.execute(select(Company).where(Company.verification_status == "REJECTED").limit(300))).scalars().all()
            rej_jobs = (await db.execute(select(Job).where(Job.status.in_(["REJECTED", "SUSPENDED"])).limit(300))).scalars().all()

            headers = ["Entity Type", "Name / Email", "Status", "Reason / Notes", "Date"]
            rows = []
            for u in sus_users:
                rows.append(["User Account", fmt_email(u.email), u.account_status, "Suspended by Administration", _fmt_dt(u.updated_at)])
            for c in rej_comps:
                rows.append(["Organisation", c.name, c.verification_status, c.rejection_reason or "Verification Rejected", _fmt_dt(c.updated_at)])
            for j in rej_jobs:
                rows.append(["Job Listing", j.job_title, j.status, j.moderation_notes or "Moderation Action", _fmt_dt(j.updated_at)])
            summary_metrics = [{"label": "Flagged / Restricted Entities", "value": len(rows)}]

        else:
            stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(1000)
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
                    _fmt_dt(l.created_at),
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