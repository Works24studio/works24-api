import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import (
    send_password_changed_alert_email,
    send_password_reset_otp_email,
    send_verification_otp_email,
)
from app.core.exceptions import (
    AccountSuspendedError,
    InvalidCredentialsError,
    PermissionDeniedError,
    Works24Exception,
)
from app.core.redis import (
    cache_delete_pattern,
    check_login_rate_limit,
    consume_email_otp_verified,
    consume_password_reset_token,
    generate_and_store_otp,
    issue_password_reset_otp,
    verify_password_reset_otp_and_mint_token,
    verify_stored_otp,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
    mask_ip_address,
    verify_password,
)
from app.platform.modules.auth.repository import PlatformAuthRepository
from app.platform.modules.auth.schemas import (
    CandidateRegisterRequest,
    EmployerRegisterRequest,
    ResetPasswordRequest,
)
from app.shared.guards.platform_guard import PLATFORM_TOKEN_AUDIENCE
from app.shared.models.candidate import CandidateProfile
from app.shared.models.company import Company, CompanyMember
from app.shared.models.rbac import UserRoleAssignment
from app.shared.models.user import RefreshToken, User, UserCredential
from app.shared.rbac.constants import RoleName
from app.shared.rbac.service import PermissionService

logger = logging.getLogger(__name__)


def _fire_and_forget_email(coro) -> None:
    """Dispatches transactional email in background so auth responses return in <100ms."""
    task = asyncio.create_task(coro)

    def _log_exc(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.error("Background auth email failed: %s", t.exception())

    task.add_done_callback(_log_exc)


class PlatformAuthService:
    @staticmethod
    async def send_otp(email: str, purpose: str = "verify_email", recipient_name: str = "there") -> None:
        try:
            code = await generate_and_store_otp(email=email, purpose=purpose)
        except ValueError as exc:
            raise Works24Exception(message=str(exc), status_code=429, code="OTP_COOLDOWN") from exc

        _fire_and_forget_email(
            send_verification_otp_email(to_email=email, code=code, recipient_name=recipient_name)
        )

    @staticmethod
    async def verify_otp(db: AsyncSession, email: str, code: str, purpose: str = "verify_email") -> bool:
        valid = await verify_stored_otp(email=email, code=code, purpose=purpose)
        if not valid:
            raise Works24Exception(
                message="That verification code is incorrect or has expired. Please request a new one.",
                status_code=400,
                code="INVALID_OTP",
            )

        user = await PlatformAuthRepository.get_user_by_email(db, email.strip().lower())
        if user and not user.is_verified:
            user.is_verified = True
            await db.commit()

        return True

    @staticmethod
    def _compute_routing_hints(auth_ctx, candidate_profile: CandidateProfile | None) -> tuple[str, str | None, str]:
        """Determines primary_portal, active_company_id, and exact post-auth next_route."""
        if auth_ctx.companies:
            primary_company = auth_ctx.companies[0]
            active_company_id = str(primary_company.company_id)
            next_route = (
                "/employer/jobs"
                if primary_company.verification_status == "VERIFIED"
                else "/employer/profile"
            )
            return "EMPLOYER", active_company_id, next_route

        completeness = getattr(candidate_profile, "completeness_score", 0) or 0
        next_route = "/candidate/home" if completeness >= 60 else "/candidate/profile"
        return "CANDIDATE", None, next_route

    @staticmethod
    async def _build_auth_response(db: AsyncSession, user: User) -> dict:
        auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
        candidate_profile = await PlatformAuthRepository.get_candidate_profile(db=db, user_id=user.id)

        if (
            RoleName.SUPER_ADMIN.value in auth_ctx.global_roles
            and len(auth_ctx.global_roles) == 1
            and not auth_ctx.companies
        ):
            raise PermissionDeniedError("Admin team members must sign in via the Works24 Admin Console.")

        primary_portal, active_company_id, next_route = PlatformAuthService._compute_routing_hints(
            auth_ctx, candidate_profile
        )

        access_token = create_access_token(
            subject=user.id,
            extra_claims={
                "aud": PLATFORM_TOKEN_AUDIENCE,
                "portal": "PLATFORM",
                "global_roles": auth_ctx.global_roles,
                "company_ids": [str(c.company_id) for c in auth_ctx.companies],
            },
        )
        raw_refresh, token_hash, expires_at = create_refresh_token()

        db.add(
            RefreshToken(
                user_id=user.id,
                token_hash=token_hash,
                expires_at=expires_at,
            )
        )
        await db.commit()

        return {
            "access_token": access_token,
            "refresh_token": raw_refresh,
            "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "primary_portal": primary_portal,
            "active_company_id": active_company_id,
            "next_route": next_route,
            "user": {
                "id": user.id,
                "email": user.email,
                "phone": user.phone,
                "account_status": user.account_status,
                "is_verified": user.is_verified,
                "candidate_profile_id": candidate_profile.id if candidate_profile else None,
                "full_name": candidate_profile.full_name if candidate_profile else None,
                "primary_portal": primary_portal,
                "active_company_id": active_company_id,
                "next_route": next_route,
                "global_roles": auth_ctx.global_roles,
                "global_permissions": auth_ctx.global_permissions,
                "companies": [
                    {
                        "company_id": c.company_id,
                        "company_name": c.company_name,
                        "account_type": c.account_type,
                        "verification_status": c.verification_status,
                        "roles": c.roles,
                        "permissions": c.permissions,
                    }
                    for c in auth_ctx.companies
                ],
                "created_at": user.created_at,
            },
        }

    @staticmethod
    async def register_candidate(db: AsyncSession, payload: CandidateRegisterRequest) -> dict:
        normalized_email = payload.email.strip().lower()
        existing = await PlatformAuthRepository.get_user_by_email(db, normalized_email)
        if existing:
            raise Works24Exception(
                message="An account with this email already exists. Try signing in instead.",
                status_code=409,
                code="EMAIL_ALREADY_REGISTERED",
            )

        otp_verified = await consume_email_otp_verified(normalized_email, purpose="verify_email")

        user = User(
            email=normalized_email,
            phone=payload.phone.strip() if payload.phone else None,
            account_status="ACTIVE",
            is_verified=otp_verified,
        )
        db.add(user)
        await db.flush()

        db.add(UserCredential(user_id=user.id, password_hash=hash_password(payload.password)))

        candidate_role = await PlatformAuthRepository.get_role_by_name(db, RoleName.CANDIDATE.value)
        db.add(
            UserRoleAssignment(
                user_id=user.id,
                role_id=candidate_role.id,
                company_id=None,
            )
        )

        profile = CandidateProfile(
            user_id=user.id,
            full_name=payload.full_name.strip(),
        )
        db.add(profile)
        await db.flush()

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_REGISTERED",
            resource_type="USER",
            resource_id=user.id,
        )

        return await PlatformAuthService._build_auth_response(db=db, user=user)

    @staticmethod
    async def register_employer(db: AsyncSession, payload: EmployerRegisterRequest) -> dict:
        if not payload.is_authorized:
            raise Works24Exception(
                message="Please confirm that you're authorized to hire on behalf of this organization.",
                status_code=400,
                code="AUTHORIZATION_REQUIRED",
            )

        normalized_email = payload.work_email.strip().lower()
        existing = await PlatformAuthRepository.get_user_by_email(db, normalized_email)
        if existing:
            raise Works24Exception(
                message="An account with this work email already exists. Try signing in instead.",
                status_code=409,
                code="EMAIL_ALREADY_REGISTERED",
            )

        if not await consume_email_otp_verified(normalized_email, purpose="verify_email"):
            raise Works24Exception(
                message="Please verify your work email with the 6-digit code before creating your hiring account.",
                status_code=400,
                code="WORK_EMAIL_NOT_VERIFIED",
            )

        user = User(
            email=normalized_email,
            phone=payload.phone.strip() if payload.phone else None,
            account_status="ACTIVE",
            is_verified=True,
        )
        db.add(user)
        await db.flush()

        db.add(UserCredential(user_id=user.id, password_hash=hash_password(payload.password)))

        company = Company(
            name=payload.organisation_name.strip(),
            account_type=payload.account_type,
            verification_status="PENDING",
        )
        db.add(company)
        await db.flush()

        db.add(
            CompanyMember(
                company_id=company.id,
                user_id=user.id,
                membership_status="ACTIVE",
            )
        )

        employer_admin_role = await PlatformAuthRepository.get_role_by_name(
            db, RoleName.EMPLOYER_ADMIN.value
        )
        db.add(
            UserRoleAssignment(
                user_id=user.id,
                role_id=employer_admin_role.id,
                company_id=company.id,
            )
        )

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="EMPLOYER_REGISTERED",
            resource_type="COMPANY",
            resource_id=company.id,
        )

        return await PlatformAuthService._build_auth_response(db=db, user=user)

    @staticmethod
    async def login(db: AsyncSession, email: str, password: str) -> dict:
        normalized_email = email.strip().lower()

        if not await check_login_rate_limit(f"platform:{normalized_email}", max_attempts=10, window_seconds=300):
            raise Works24Exception(
                message="Too many sign-in attempts. Please wait 5 minutes before trying again.",
                status_code=429,
                code="RATE_LIMITED",
            )

        record = await PlatformAuthRepository.get_user_with_credential(db, normalized_email)
        if not record:
            raise InvalidCredentialsError()

        user, credential = record

        if not verify_password(password, credential.password_hash):
            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="PLATFORM_LOGIN_FAILED",
                resource_type="AUTH",
                resource_id=user.id,
            )
            await db.commit()
            raise InvalidCredentialsError()

        if user.account_status != "ACTIVE":
            raise AccountSuspendedError()

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="PLATFORM_LOGIN_SUCCESS",
            resource_type="AUTH",
            resource_id=user.id,
        )

        return await PlatformAuthService._build_auth_response(db=db, user=user)

    @staticmethod
    async def refresh_session(db: AsyncSession, raw_refresh_token: str) -> dict:
        token_hash = hash_refresh_token(raw_refresh_token)
        now = datetime.now(timezone.utc)

        record = await PlatformAuthRepository.get_refresh_token_with_user(db, token_hash)
        if not record:
            raise InvalidCredentialsError("Your session could not be renewed. Please sign in again.")

        stored_token, user = record
        if stored_token.revoked_at is not None or stored_token.expires_at <= now:
            raise InvalidCredentialsError("Your session has expired. Please sign in again.")

        if user.account_status != "ACTIVE":
            raise AccountSuspendedError()

        stored_token.revoked_at = now
        return await PlatformAuthService._build_auth_response(db=db, user=user)

    @staticmethod
    async def logout(db: AsyncSession, user: User, raw_refresh_token: str) -> None:
        token_hash = hash_refresh_token(raw_refresh_token)
        stmt = select(RefreshToken).where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.user_id == user.id,
            RefreshToken.revoked_at.is_(None),
        )
        stored_token = (await db.execute(stmt)).scalar_one_or_none()
        if stored_token:
            stored_token.revoked_at = datetime.now(timezone.utc)

        await cache_delete_pattern(f"auth:perm:{user.id}:*")
        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="PLATFORM_LOGOUT",
            resource_type="AUTH",
            resource_id=user.id,
        )
        await db.commit()

    @staticmethod
    async def get_user_summary(db: AsyncSession, user: User) -> dict:
        auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
        candidate_profile = await PlatformAuthRepository.get_candidate_profile(db=db, user_id=user.id)
        primary_portal, active_company_id, next_route = PlatformAuthService._compute_routing_hints(
            auth_ctx, candidate_profile
        )
        return {
            "id": user.id,
            "email": user.email,
            "phone": user.phone,
            "account_status": user.account_status,
            "is_verified": user.is_verified,
            "candidate_profile_id": candidate_profile.id if candidate_profile else None,
            "full_name": candidate_profile.full_name if candidate_profile else None,
            "primary_portal": primary_portal,
            "active_company_id": active_company_id,
            "next_route": next_route,
            "global_roles": auth_ctx.global_roles,
            "global_permissions": auth_ctx.global_permissions,
            "companies": [
                {
                    "company_id": c.company_id,
                    "company_name": c.company_name,
                    "account_type": c.account_type,
                    "verification_status": c.verification_status,
                    "roles": c.roles,
                    "permissions": c.permissions,
                }
                for c in auth_ctx.companies
            ],
            "created_at": user.created_at,
        }

    @staticmethod
    async def request_password_reset(db: AsyncSession, email: str, client_ip: str) -> None:
        normalized_email = email.strip().lower()
        try:
            code = await issue_password_reset_otp(
                email=normalized_email,
                client_ip=client_ip,
                portal="platform",
            )
        except ValueError as exc:
            raise Works24Exception(message=str(exc), status_code=429, code="RATE_LIMITED") from exc

        user = await PlatformAuthRepository.get_user_by_email(db, normalized_email)
        if user and user.account_status == "ACTIVE" and code:
            auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
            is_pure_super_admin = (
                RoleName.SUPER_ADMIN.value in auth_ctx.global_roles
                and len(auth_ctx.global_roles) == 1
                and not auth_ctx.companies
            )
            if not is_pure_super_admin:
                _fire_and_forget_email(
                    send_password_reset_otp_email(
                        to_email=normalized_email,
                        code=code,
                        portal_label="Works24",
                    )
                )
                await log_audit_event(
                    db=db,
                    actor_user_id=user.id,
                    action="PASSWORD_RESET_REQUESTED",
                    resource_type="AUTH",
                    resource_id=user.id,
                )
                await db.commit()

    @staticmethod
    async def verify_password_reset_otp(db: AsyncSession, email: str, code: str) -> str:
        normalized_email = email.strip().lower()
        try:
            reset_token = await verify_password_reset_otp_and_mint_token(
                email=normalized_email,
                code=code,
                portal="platform",
            )
        except ValueError as exc:
            user = await PlatformAuthRepository.get_user_by_email(db, normalized_email)
            if user:
                await log_audit_event(
                    db=db,
                    actor_user_id=user.id,
                    action="PASSWORD_RESET_OTP_LOCKED",
                    resource_type="AUTH",
                    resource_id=user.id,
                )
                await db.commit()
            raise Works24Exception(message=str(exc), status_code=429, code="OTP_LOCKED") from exc

        if not reset_token:
            raise Works24Exception(
                message="That reset code is invalid or expired. Please check the code or request a new one.",
                status_code=400,
                code="INVALID_RESET_OTP",
            )
        return reset_token

    @staticmethod
    async def reset_password(
        db: AsyncSession,
        payload: ResetPasswordRequest,
        client_ip: str,
    ) -> None:
        try:
            payload.validate_match()
        except ValueError as exc:
            raise Works24Exception(message=str(exc), status_code=400, code="PASSWORD_MISMATCH") from exc

        email = await consume_password_reset_token(raw_token=payload.reset_token, portal="platform")
        if not email:
            raise Works24Exception(
                message="Your reset link or code has expired. Please start a fresh password reset.",
                status_code=400,
                code="INVALID_RESET_TOKEN",
            )

        record = await PlatformAuthRepository.get_user_with_credential(db, email)
        if not record:
            raise InvalidCredentialsError("We couldn't find an account with that email.")

        user, credential = record
        if user.account_status != "ACTIVE":
            raise AccountSuspendedError()

        if verify_password(payload.new_password, credential.password_hash):
            raise Works24Exception(
                message="Please choose a new password you haven't used recently.",
                status_code=400,
                code="PASSWORD_REUSE_NOT_ALLOWED",
            )

        now = datetime.now(timezone.utc)
        credential.password_hash = hash_password(payload.new_password)
        credential.password_updated_at = now

        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

        await cache_delete_pattern(f"auth:perm:{user.id}:*")
        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="PASSWORD_RESET_COMPLETED",
            resource_type="AUTH",
            resource_id=user.id,
        )
        await db.commit()

        _fire_and_forget_email(
            send_password_changed_alert_email(
                to_email=user.email,
                changed_at_utc=now.strftime("%Y-%m-%d %H:%M:%S UTC"),
                masked_ip=mask_ip_address(client_ip),
                portal_label="Works24",
            )
        )