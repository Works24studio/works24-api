from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.employer_governance.repository import EmployerGovernanceRepository
from app.admin.modules.employer_governance.schemas import (
    CompanyVerificationRequest,
    UserAccountStatusRequest,
)
from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.shared.models.company import AgencyClient
from app.shared.models.user import RefreshToken, User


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

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"COMPANY_VERIFICATION_{payload.status}",
            resource_type="COMPANY",
            resource_id=company.id,
        )
        await db.commit()

        if company.work_email and payload.status in {"VERIFIED", "REJECTED"}:
            status_text = "Verified" if payload.status == "VERIFIED" else "Rejected"
            extra_note = (
                "<p>You can now publish jobs and manage candidates on Works24.</p>"
                if payload.status == "VERIFIED"
                else f"<p><strong>Reason:</strong> {company.rejection_reason}</p>"
            )
            await send_email(
                to_email=company.work_email,
                subject=f"Works24 Organisation Verification: {status_text}",
                html_body=(
                    f"<p>Hi {company.representative_name or 'there'},</p>"
                    f"<p>Your hiring profile for <strong>{company.name}</strong> has been marked as <strong>{status_text}</strong>.</p>"
                    f"{extra_note}"
                    f"<p><a href='{settings.EMPLOYER_PORTAL_URL}'>Open Employer Portal</a></p>"
                ),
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
        if target_user_id == admin_user.id:
            raise Works24Exception(
                message="You cannot change your own Super Admin account status.",
                status_code=400,
                code="SELF_MODIFICATION_FORBIDDEN",
            )

        target_user = (await db.execute(select(User).where(User.id == target_user_id))).scalar_one_or_none()
        if not target_user:
            raise ResourceNotFoundError("User not found.")

        target_user.account_status = payload.account_status

        # Immediately revoke all active refresh tokens when suspending a user
        if payload.account_status == "SUSPENDED":
            await db.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == target_user.id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=datetime.now(timezone.utc))
            )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"USER_ACCOUNT_{payload.account_status}",
            resource_type="USER",
            resource_id=target_user.id,
        )
        await db.commit()

        return {
            "user_id": target_user.id,
            "email": target_user.email,
            "account_status": target_user.account_status,
        }