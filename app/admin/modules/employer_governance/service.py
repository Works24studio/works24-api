import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.crm_governance.service import AdminCrmGovernanceService
from app.admin.modules.employer_governance.repository import EmployerGovernanceRepository
from app.admin.modules.employer_governance.schemas import (
    CompanyVerificationRequest,
    PermanentUserDeleteRequest,
    UserAccountStatusRequest,
)
from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete_pattern
from app.platform.modules.notifications.service import NotificationService
from app.shared.models.company import AgencyClient, CompanyMember
from app.shared.models.user import User

logger = logging.getLogger(__name__)


def _dispatch_email_non_blocking(coro) -> None:
    task = asyncio.create_task(coro)

    def _on_done(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.error("Employer governance email dispatch failed: %s", t.exception())

    task.add_done_callback(_on_done)


class EmployerGovernanceService:
    @staticmethod
    async def get_company_detail(db: AsyncSession, company_id: UUID) -> dict:
        company = await EmployerGovernanceRepository.get_company(db, company_id)
        if not company:
            raise ResourceNotFoundError("Organisation not found.")

        members = await EmployerGovernanceRepository.get_company_members_detail(db, company.id)
        clients = await EmployerGovernanceRepository.get_company_clients(db, company.id)

        return {
            "id": company.id,
            "name": company.name,
            "account_type": company.account_type,
            "profile_status": company.profile_status,
            "verification_status": company.verification_status,
            "rejection_reason": company.rejection_reason,
            "representative_name": company.representative_name,
            "representative_job_title": company.representative_job_title,
            "work_email": company.work_email,
            "work_email_verified": company.work_email_verified,
            "mobile_number": company.mobile_number,
            "alternate_contact_number": company.alternate_contact_number,
            "city": company.city,
            "industries": company.industries or [],
            "company_size": company.company_size,
            "recruitment_services": company.recruitment_services or [],
            "website": company.website,
            "logo_url": company.logo_url,
            "linkedin_url": company.linkedin_url,
            "about": company.about,
            "usual_roles": company.usual_roles or [],
            "hiring_locations": company.hiring_locations or [],
            "planned_hires": company.planned_hires,
            "recruiter_team_size": company.recruiter_team_size,
            "is_authorized": company.is_authorized,
            "terms_accepted_at": company.terms_accepted_at,
            "created_at": company.created_at,
            "updated_at": company.updated_at,
            "members": members,
            "agency_clients": clients,
        }

    @staticmethod
    async def verify_company(
        db: AsyncSession,
        company_id: UUID,
        admin_user: User,
        payload: CompanyVerificationRequest,
    ) -> dict:
        company = await EmployerGovernanceRepository.get_company(db, company_id)
        if not company:
            raise ResourceNotFoundError("Organisation not found.")

        if payload.status == "VERIFIED" and company.profile_status != "ACTIVE":
            raise Works24Exception(
                message="Cannot verify a company whose hiring profile is still in DRAFT status.",
                status_code=400,
                code="PROFILE_INCOMPLETE",
            )

        company.verification_status = payload.status
        company.rejection_reason = payload.rejection_reason.strip() if payload.rejection_reason else None

        if payload.status in {"VERIFIED", "REJECTED"}:
            member_user_ids = list(
                (
                    await db.execute(
                        select(CompanyMember.user_id).where(
                            CompanyMember.company_id == company.id,
                            CompanyMember.membership_status == "ACTIVE",
                        )
                    )
                )
                .scalars()
                .all()
            )
            if member_user_ids:
                await NotificationService.emit_bulk(
                    db,
                    user_ids=member_user_ids,
                    company_id=company.id,
                    category="SYSTEM",
                    severity="SUCCESS" if payload.status == "VERIFIED" else "WARNING",
                    title=(
                        f"Organisation Verified: {company.name}"
                        if payload.status == "VERIFIED"
                        else f"Verification Update Needed: {company.name}"
                    ),
                    message=(
                        "Your hiring profile is verified. You can now publish jobs on Works24."
                        if payload.status == "VERIFIED"
                        else f"Review feedback: {company.rejection_reason or 'Please update your hiring profile details.'}"
                    ),
                    action_url="/employer/profile",
                )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"COMPANY_VERIFICATION_{payload.status}",
            resource_type="COMPANY",
            resource_id=company.id,
        )
        await db.commit()
        await cache_delete_pattern(f"employer:profile:{company.id}*")

        if company.work_email and payload.status in {"VERIFIED", "REJECTED"}:
            status_text = "Verified" if payload.status == "VERIFIED" else "Rejected"
            extra_note = (
                "<p>You can now publish jobs and manage candidates on Works24.</p>"
                if payload.status == "VERIFIED"
                else f"<p><strong>Reason:</strong> {company.rejection_reason}</p>"
            )
            _dispatch_email_non_blocking(
                send_email(
                    to_email=company.work_email,
                    subject=f"Works24 Organisation Verification: {status_text}",
                    html_body=(
                        f"<p>Hi {company.representative_name or 'there'},</p>"
                        f"<p>Your hiring profile for <strong>{company.name}</strong> has been marked as <strong>{status_text}</strong>.</p>"
                        f"{extra_note}"
                        f"<p><a href='{settings.EMPLOYER_PORTAL_URL}'>Open Employer Portal</a></p>"
                    ),
                )
            )

        return await EmployerGovernanceService.get_company_detail(db, company.id)

    @staticmethod
    async def verify_agency_client(
        db: AsyncSession,
        client_id: UUID,
        admin_user: User,
        is_verified: bool,
    ) -> AgencyClient:
        client = (await db.execute(select(AgencyClient).where(AgencyClient.id == client_id))).scalar_one_or_none()
        if not client:
            raise ResourceNotFoundError("Agency client company not found.")

        client.is_verified = is_verified
        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action="AGENCY_CLIENT_VERIFIED" if is_verified else "AGENCY_CLIENT_UNVERIFIED",
            resource_type="AGENCY_CLIENT",
            resource_id=client.id,
        )
        await db.commit()
        await db.refresh(client)
        return client

    @staticmethod
    async def update_user_account_status(
        db: AsyncSession,
        target_user_id: UUID,
        admin_user: User,
        payload: UserAccountStatusRequest,
    ) -> dict:
        """
        Unified suspension / reinstatement handler for any Candidate, Employer, or Recruiter:
        - Requires mandatory reason
        - Preserves all profile & company data
        - Revokes active sessions & auth caches on suspension
        - Dispatches Resend notification email
        """
        return await AdminCrmGovernanceService.update_user_account_status(
            db=db,
            target_user_id=target_user_id,
            new_status=payload.account_status,
            reason=payload.reason,
            actor_admin=admin_user,
        )

    @staticmethod
    async def permanently_delete_user(
        db: AsyncSession,
        target_user_id: UUID,
        admin_user: User,
        payload: PermanentUserDeleteRequest,
    ) -> dict:
        """
        Permanent account deletion (MoM Item 2), strictly separated from suspension.
        """
        return await AdminCrmGovernanceService.permanently_delete_user(
            db=db,
            target_user_id=target_user_id,
            confirm_email=payload.confirm_email,
            reason=payload.reason,
            actor_admin=admin_user,
        )