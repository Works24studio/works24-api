from enum import StrEnum


class RoleName(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    SUPPORT_LEAD = "SUPPORT_LEAD"
    SUPPORT_AGENT = "SUPPORT_AGENT"
    CANDIDATE = "CANDIDATE"
    EMPLOYER_ADMIN = "EMPLOYER_ADMIN"
    RECRUITER = "RECRUITER"


class PermissionCode(StrEnum):
    # Super Admin & CRM Governance
    ADMIN_USERS_MANAGE = "admin:users:manage"
    ADMIN_USER_STATUS_MANAGE = "admin:user:status:manage"
    ADMIN_STAFF_MANAGE = "admin:staff:manage"
    ADMIN_COMPANIES_VERIFY = "admin:companies:verify"
    ADMIN_JOBS_MODERATE = "admin:jobs:moderate"
    ADMIN_AUDIT_READ = "admin:audit:read"

    # Customer Support Helpdesk (Admin Portal)
    ADMIN_SUPPORT_MANAGE = "admin:support:manage"
    ADMIN_SUPPORT_ASSIGN = "admin:support:assign"

    # Company & Hiring Profile (Employer / Recruitment Agency)
    COMPANY_PROFILE_READ = "company:profile:read"
    COMPANY_PROFILE_WRITE = "company:profile:write"
    COMPANY_MEMBERS_INVITE = "company:members:invite"
    COMPANY_CLIENTS_MANAGE = "company:clients:manage"

    # Job Postings & ATS
    JOB_CREATE = "job:create"
    JOB_PUBLISH = "job:publish"
    JOB_EDIT = "job:edit"
    APPLICATION_REVIEW = "application:review"
    APPLICATION_STATUS_UPDATE = "application:status:update"

    # Candidate Profile, CV Sync & Applications
    CANDIDATE_PROFILE_READ = "candidate:profile:read"
    CANDIDATE_PROFILE_WRITE = "candidate:profile:write"
    CANDIDATE_CV_MANAGE = "candidate:cv:manage"
    CANDIDATE_JOB_APPLY = "candidate:job:apply"


ROLE_PERMISSION_MAP: dict[RoleName, list[PermissionCode]] = {
    RoleName.SUPER_ADMIN: [
        PermissionCode.ADMIN_USERS_MANAGE,
        PermissionCode.ADMIN_USER_STATUS_MANAGE,
        PermissionCode.ADMIN_STAFF_MANAGE,
        PermissionCode.ADMIN_COMPANIES_VERIFY,
        PermissionCode.ADMIN_JOBS_MODERATE,
        PermissionCode.ADMIN_AUDIT_READ,
        PermissionCode.ADMIN_SUPPORT_MANAGE,
        PermissionCode.ADMIN_SUPPORT_ASSIGN,
    ],
    RoleName.SUPPORT_LEAD: [
        PermissionCode.ADMIN_SUPPORT_MANAGE,
        PermissionCode.ADMIN_SUPPORT_ASSIGN,
        PermissionCode.ADMIN_USERS_MANAGE,
        PermissionCode.ADMIN_AUDIT_READ,
    ],
    RoleName.SUPPORT_AGENT: [
        PermissionCode.ADMIN_SUPPORT_MANAGE,
    ],
    RoleName.CANDIDATE: [
        PermissionCode.CANDIDATE_PROFILE_READ,
        PermissionCode.CANDIDATE_PROFILE_WRITE,
        PermissionCode.CANDIDATE_CV_MANAGE,
        PermissionCode.CANDIDATE_JOB_APPLY,
    ],
    RoleName.EMPLOYER_ADMIN: [
        PermissionCode.COMPANY_PROFILE_READ,
        PermissionCode.COMPANY_PROFILE_WRITE,
        PermissionCode.COMPANY_MEMBERS_INVITE,
        PermissionCode.COMPANY_CLIENTS_MANAGE,
        PermissionCode.JOB_CREATE,
        PermissionCode.JOB_PUBLISH,
        PermissionCode.JOB_EDIT,
        PermissionCode.APPLICATION_REVIEW,
        PermissionCode.APPLICATION_STATUS_UPDATE,
    ],
    RoleName.RECRUITER: [
        PermissionCode.COMPANY_PROFILE_READ,
        PermissionCode.COMPANY_CLIENTS_MANAGE,
        PermissionCode.JOB_CREATE,
        PermissionCode.JOB_PUBLISH,
        PermissionCode.JOB_EDIT,
        PermissionCode.APPLICATION_REVIEW,
        PermissionCode.APPLICATION_STATUS_UPDATE,
    ],
}