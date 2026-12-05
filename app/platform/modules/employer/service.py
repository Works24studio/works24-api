import asyncio
import logging
import secrets
from datetime import datetime, timezone
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete, cache_delete_pattern, is_email_otp_verified
from app.core.security import hash_password
from app.core.storage import delete_company_logo, upload_company_logo
from app.platform.modules.employer.constants import (
    COMPANY_SIZE_OPTIONS,
    INDUSTRY_OPTIONS,
    RECRUITMENT_SERVICE_OPTIONS,
)
from app.platform.modules.employer.repository import EmployerRepository
from app.platform.modules.employer.schemas import (
    AgencyClientCreateRequest,
    HiringProfileDraftRequest,
    HiringProfileSubmitRequest,
    TeamMemberInviteRequest,
)
from app.shared.models.company import AgencyClient, Company, CompanyMember
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.user import User, UserCredential

logger = logging.getLogger(__name__)


def _fire_and_forget(coro) -> None:
    task = asyncio.create_task(coro)

    def _on_done(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.warning("Background employer task failed: %s", t.exception())

    task.add_done_callback(_on_done)


class EmployerService:
    @staticmethod
    async def _invalidate_employer_pipeline_caches(company_id: UUID, user_id: UUID | None = None) -> None:
        await cache_delete(f"employer:team:{company_id}")
        await cache_delete_pattern("public:jobs:*")
        await cache_delete_pattern(f"employer:jobs:{company_id}:*")
        if user_id:
            await cache_delete_pattern(f"auth:perm:{user_id}:*")

    @staticmethod
    def get_form_metadata() -> dict:
        return {
            "account_types": ["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"],
            "company_size_options": COMPANY_SIZE_OPTIONS,
            "recruitment_service_options": RECRUITMENT_SERVICE_OPTIONS,
            "industry_options": INDUSTRY_OPTIONS,
            "accepted_logo_formats": ["PNG", "JPG"],
        }

    @staticmethod
    def _serialize_profile(company: Company) -> dict:
        cta_label = (
            "Post a Client Vacancy"
            if company.account_type == "RECRUITMENT_AGENCY"
            else "Post Your First Job"
        )
        return {
            "id": company.id,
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
            "organisation_name": company.name,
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
            "can_create_jobs": company.profile_status == "ACTIVE",
            "next_cta_label": cta_label,
            "created_at": company.created_at,
            "updated_at": company.updated_at,
        }

    @staticmethod
    async def get_profile(db: AsyncSession, company_id: UUID) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")
        return EmployerService._serialize_profile(company)

    @staticmethod
    async def switch_account_type(
        db: AsyncSession,
        company_id: UUID,
        actor_user: User,
        new_account_type: str,
    ) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        if company.account_type != new_account_type:
            company.account_type = new_account_type
            company.is_authorized = False
            if new_account_type == "DIRECT_EMPLOYER":
                company.recruitment_services = []
                company.recruiter_team_size = None
                if len(company.industries or []) > 1:
                    company.industries = company.industries[:1]
            else:
                company.company_size = None
                company.planned_hires = None

            await log_audit_event(
                db=db,
                actor_user_id=actor_user.id,
                action="HIRING_PROFILE_TYPE_SWITCHED",
                resource_type="COMPANY",
                resource_id=company.id,
            )
            await db.commit()
            await db.refresh(company)
            await EmployerService._invalidate_employer_pipeline_caches(company.id, actor_user.id)

        return EmployerService._serialize_profile(company)

    @staticmethod
    async def save_draft(
        db: AsyncSession,
        company_id: UUID,
        actor_user: User,
        payload: HiringProfileDraftRequest,
    ) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        data = payload.model_dump(exclude_unset=True)
        if "organisation_name" in data and data["organisation_name"]:
            company.name = data.pop("organisation_name").strip()
        else:
            data.pop("organisation_name", None)

        if "account_type" in data and data["account_type"] and data["account_type"] != company.account_type:
            company.account_type = data.pop("account_type")
            company.is_authorized = False
        else:
            data.pop("account_type", None)

        for field, value in data.items():
            setattr(company, field, value)

        if company.profile_status != "ACTIVE":
            company.profile_status = "DRAFT"

        await log_audit_event(
            db=db,
            actor_user_id=actor_user.id,
            action="HIRING_PROFILE_DRAFT_SAVED",
            resource_type="COMPANY",
            resource_id=company.id,
        )
        await db.commit()
        await db.refresh(company)
        await EmployerService._invalidate_employer_pipeline_caches(company.id, actor_user.id)

        return {
            "message": "Your hiring profile draft is saved—finish and publish whenever you're ready.",
            "profile": EmployerService._serialize_profile(company),
        }

    @staticmethod
    async def submit_profile(
        db: AsyncSession,
        company_id: UUID,
        actor_user: User,
        payload: HiringProfileSubmitRequest,
    ) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        normalized_work_email = payload.work_email.strip().lower()
        already_verified_same_email = (
            company.work_email == normalized_work_email and company.work_email_verified
        ) or (actor_user.email == normalized_work_email and actor_user.is_verified)

        if not already_verified_same_email:
            otp_ok = await is_email_otp_verified(normalized_work_email, purpose="verify_email")
            if not otp_ok:
                raise Works24Exception(
                    message="Please verify your work email with the 6-digit code before saving your profile.",
                    status_code=400,
                    code="WORK_EMAIL_NOT_VERIFIED",
                )

        company.account_type = payload.account_type
        company.representative_name = payload.representative_name.strip()
        company.representative_job_title = payload.representative_job_title.strip()
        company.work_email = normalized_work_email
        company.work_email_verified = True
        company.mobile_number = payload.mobile_number.strip()
        company.alternate_contact_number = (
            payload.alternate_contact_number.strip() if payload.alternate_contact_number else None
        )

        company.name = payload.organisation_name.strip()
        company.city = payload.city.strip()
        company.industries = payload.industries
        company.company_size = payload.company_size
        company.recruitment_services = payload.recruitment_services

        company.website = payload.website.strip() if payload.website else None
        company.linkedin_url = payload.linkedin_url.strip() if payload.linkedin_url else None
        company.about = payload.about.strip() if payload.about else None

        company.usual_roles = payload.usual_roles
        company.hiring_locations = payload.hiring_locations
        company.planned_hires = payload.planned_hires
        company.recruiter_team_size = payload.recruiter_team_size

        company.is_authorized = payload.is_authorized
        if not company.terms_accepted_at:
            company.terms_accepted_at = datetime.now(timezone.utc)

        is_first_creation = company.profile_status == "DRAFT"
        company.profile_status = "ACTIVE"

        await log_audit_event(
            db=db,
            actor_user_id=actor_user.id,
            action="HIRING_PROFILE_CREATED" if is_first_creation else "HIRING_PROFILE_UPDATED",
            resource_type="COMPANY",
            resource_id=company.id,
        )
        await db.commit()
        await db.refresh(company)
        await EmployerService._invalidate_employer_pipeline_caches(company.id, actor_user.id)

        return EmployerService._serialize_profile(company)

    @staticmethod
    async def upload_or_replace_logo(
        db: AsyncSession,
        company_id: UUID,
        actor_user: User,
        file: UploadFile,
    ) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        old_public_id = company.logo_public_id
        uploaded = await upload_company_logo(file=file, company_id=str(company.id))

        company.logo_public_id = uploaded.public_id
        company.logo_url = uploaded.secure_url

        if old_public_id:
            _fire_and_forget(asyncio.to_thread(delete_company_logo, old_public_id))

        await log_audit_event(
            db=db,
            actor_user_id=actor_user.id,
            action="COMPANY_LOGO_UPDATED",
            resource_type="COMPANY",
            resource_id=company.id,
        )
        await db.commit()
        await EmployerService._invalidate_employer_pipeline_caches(company.id, actor_user.id)
        return {"logo_url": company.logo_url, "message": "Your organization logo has been updated."}

    @staticmethod
    async def remove_logo(db: AsyncSession, company_id: UUID, actor_user: User) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        if company.logo_public_id:
            old_public_id = company.logo_public_id
            company.logo_public_id = None
            company.logo_url = None
            _fire_and_forget(asyncio.to_thread(delete_company_logo, old_public_id))

            await log_audit_event(
                db=db,
                actor_user_id=actor_user.id,
                action="COMPANY_LOGO_REMOVED",
                resource_type="COMPANY",
                resource_id=company.id,
            )
            await db.commit()
            await EmployerService._invalidate_employer_pipeline_caches(company.id, actor_user.id)

        return {"logo_url": None, "message": "Organization logo removed."}

    @staticmethod
    async def invite_team_member(
        db: AsyncSession,
        company_id: UUID,
        actor_user: User,
        payload: TeamMemberInviteRequest,
    ) -> dict:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        normalized_email = payload.email.strip().lower()
        target_user = (await db.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()

        if not target_user:
            temp_password = f"W24@{secrets.token_urlsafe(8)}"
            target_user = User(email=normalized_email, account_status="ACTIVE", is_verified=False)
            db.add(target_user)
            await db.flush()
            db.add(UserCredential(user_id=target_user.id, password_hash=hash_password(temp_password)))

        existing_member = (
            await db.execute(
                select(CompanyMember).where(
                    CompanyMember.company_id == company.id,
                    CompanyMember.user_id == target_user.id,
                )
            )
        ).scalar_one_or_none()

        if existing_member:
            raise Works24Exception(
                message="This team member is already part of your hiring workspace.",
                status_code=409,
                code="MEMBER_ALREADY_EXISTS",
            )

        member = CompanyMember(
            company_id=company.id,
            user_id=target_user.id,
            job_title=payload.job_title.strip(),
            membership_status="ACTIVE",
            invited_by_user_id=actor_user.id,
        )
        db.add(member)

        role = (await db.execute(select(Role).where(Role.name == payload.role_name))).scalar_one()
        db.add(
            UserRoleAssignment(
                user_id=target_user.id,
                role_id=role.id,
                company_id=company.id,
            )
        )

        await log_audit_event(
            db=db,
            actor_user_id=actor_user.id,
            action="COMPANY_MEMBER_INVITED",
            resource_type="COMPANY_MEMBER",
            resource_id=target_user.id,
        )
        await db.commit()
        await EmployerService._invalidate_employer_pipeline_caches(company.id, target_user.id)

        _fire_and_forget(
            send_email(
                to_email=normalized_email,
                subject=f"Welcome to {company.name} on Works24",
                html_body=(
                    f"<p>Hi {payload.full_name},</p>"
                    f"<p>You've been added as <strong>{payload.role_name.replace('_', ' ').title()}</strong> "
                    f"for <strong>{company.name}</strong> on Works24.</p>"
                ),
            )
        )

        return {
            "membership_id": member.id,
            "user_id": target_user.id,
            "email": target_user.email,
            "job_title": member.job_title,
            "membership_status": member.membership_status,
            "roles": [payload.role_name],
        }

    @staticmethod
    async def add_agency_client(
        db: AsyncSession,
        company_id: UUID,
        actor_user: User,
        payload: AgencyClientCreateRequest,
    ) -> AgencyClient:
        company = await EmployerRepository.get_company_by_id(db, company_id)
        if not company:
            raise ResourceNotFoundError("We couldn't find that hiring workspace.")

        if company.account_type != "RECRUITMENT_AGENCY":
            raise Works24Exception(
                message="Client company management is available for Recruitment Agency accounts.",
                status_code=403,
                code="AGENCY_ONLY_FEATURE",
            )

        existing = await EmployerRepository.get_agency_client_by_name(db, company.id, payload.client_name)
        if existing:
            return existing

        client = AgencyClient(
            agency_company_id=company.id,
            client_name=payload.client_name.strip(),
            industry=payload.industry.strip() if payload.industry else None,
            city=payload.city.strip() if payload.city else None,
            website=payload.website.strip() if payload.website else None,
            is_verified=False,
        )
        db.add(client)
        await db.flush()

        await log_audit_event(
            db=db,
            actor_user_id=actor_user.id,
            action="AGENCY_CLIENT_ADDED",
            resource_type="AGENCY_CLIENT",
            resource_id=client.id,
        )
        await db.commit()
        await db.refresh(client)
        await EmployerService._invalidate_employer_pipeline_caches(company.id, actor_user.id)
        return client