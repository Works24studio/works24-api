import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.auth.schemas import AdminResetPasswordRequest
from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_password_changed_alert_email, send_password_reset_otp_email
from app.core.exceptions import (
    AccountSuspendedError,
    InvalidCredentialsError,
    PermissionDeniedError,
    Works24Exception,
)
from app.core.redis import (
    atomic_rate_limit,
    cache_delete_pattern,
    check_login_rate_limit,
    consume_password_reset_token,
    issue_password_reset_otp,
    verify_password_reset_otp_and_mint_token,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
    mask_ip_address,
    verify_password,
)
from app.shared.guards.admin_guard import ADMIN_PORTAL_ROLES, ADMIN_TOKEN_AUDIENCE
from app.shared.models.user import RefreshToken, User, UserCredential
from app.shared.rbac.constants import RoleName
from app.shared.rbac.service import PermissionService

logger = logging.getLogger(__name__)


def _fire_and_forget_admin_email(coro) -> None:
    """Dispatches transactional security emails asynchronously to eliminate timing leaks and latency."""
    task = asyncio.create_task(coro)

    def _log_exc(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.error("Background admin security email failed: %s", t.exception())

    task.add_done_callback(_log_exc)


class AdminAuthService:
    @staticmethod
    def _has_admin_portal_access(global_roles: list[str]) -> bool:
        return any(role in ADMIN_PORTAL_ROLES for role in global_roles)

    @staticmethod
    def _compute_next_route(global_roles: list[str]) -> str:
        if (
            RoleName.SUPPORT_AGENT.value in global_roles
            and RoleName.SUPER_ADMIN.value not in global_roles
            and RoleName.SUPPORT_LEAD.value not in global_roles
        ):
            return "/admin/support"
        return "/admin/dashboard"

    @staticmethod
    async def login(
        db: AsyncSession,
        email: str,
        password: str,
        client_ip: str = "unknown",
    ) -> dict:
        normalized_email = email.strip().lower()

        # 1. Dual-layer rate limiting (per-IP + per-email)
        if not await atomic_rate_limit(f"ratelimit:admin_ip:{client_ip}", limit=15, window_seconds=300):
            raise Works24Exception(
                message="Too many sign-in attempts from this network. Please wait 5 minutes and try again.",
                status_code=429,
                code="RATE_LIMITED",
            )

        if not await check_login_rate_limit(f"admin:{normalized_email}", max_attempts=6, window_seconds=300):
            raise Works24Exception(
                message="Too many failed sign-in attempts for this account. Please wait 5 minutes.",
                status_code=429,
                code="RATE_LIMITED",
            )

        # 2. Fetch user and password credential
        stmt = (
            select(User, UserCredential)
            .join(UserCredential, UserCredential.user_id == User.id)
            .where(User.email == normalized_email)
        )
        row = (await db.execute(stmt)).first()
        if not row:
            raise InvalidCredentialsError()

        user, credential = row

        # 3. Verify password and account status
        if not verify_password(password, credential.password_hash):
            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="ADMIN_LOGIN_FAILED",
                resource_type="AUTH",
                resource_id=user.id,
            )
            await db.commit()
            raise InvalidCredentialsError()

        if user.account_status != "ACTIVE":
            raise AccountSuspendedError()

        # 4. Enforce Admin / Support Staff realm privileges
        auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
        if not AdminAuthService._has_admin_portal_access(auth_ctx.global_roles):
            await log_audit_event(
                db=db,
                actor_user_id=user.id,
                action="ADMIN_LOGIN_UNAUTHORIZED_ROLE",
                resource_type="AUTH",
                resource_id=user.id,
            )
            await db.commit()
            raise PermissionDeniedError("Access restricted to authorized Works24 Admin and Support Staff.")

        next_route = AdminAuthService._compute_next_route(auth_ctx.global_roles)

        # 5. Issue aud="works24-admin" JWT + rotated refresh token
        access_token = create_access_token(
            subject=user.id,
            extra_claims={
                "aud": ADMIN_TOKEN_AUDIENCE,
                "portal": "ADMIN",
                "roles": auth_ctx.global_roles,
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

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="ADMIN_LOGIN_SUCCESS",
            resource_type="AUTH",
            resource_id=user.id,
        )
        await db.commit()

        return {
            "access_token": access_token,
            "refresh_token": raw_refresh,
            "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "primary_portal": "ADMIN",
            "next_route": next_route,
            "admin": {
                "id": user.id,
                "email": user.email,
                "account_status": user.account_status,
                "primary_portal": "ADMIN",
                "next_route": next_route,
                "roles": auth_ctx.global_roles,
                "permissions": auth_ctx.global_permissions,
                "created_at": user.created_at,
            },
        }

    @staticmethod
    async def refresh_session(db: AsyncSession, raw_refresh_token: str) -> dict:
        token_hash = hash_refresh_token(raw_refresh_token)
        now = datetime.now(timezone.utc)

        # Row-level lock prevents concurrent multi-tab token refresh race conditions
        stmt = (
            select(RefreshToken, User)
            .join(User, User.id == RefreshToken.user_id)
            .where(RefreshToken.token_hash == token_hash)
            .with_for_update(of=RefreshToken)
        )
        row = (await db.execute(stmt)).first()
        if not row:
            raise InvalidCredentialsError("Your admin session could not be renewed. Please sign in again.")

        stored_token, user = row
        if stored_token.revoked_at is not None or stored_token.expires_at <= now:
            raise InvalidCredentialsError("Your admin session has expired. Please sign in again.")

        if user.account_status != "ACTIVE":
            raise AccountSuspendedError()

        auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
        if not AdminAuthService._has_admin_portal_access(auth_ctx.global_roles):
            raise PermissionDeniedError("Access restricted to authorized Works24 Admin and Support Staff.")

        next_route = AdminAuthService._compute_next_route(auth_ctx.global_roles)

        stored_token.revoked_at = now
        new_raw_refresh, new_hash, new_expires_at = create_refresh_token()
        db.add(
            RefreshToken(
                user_id=user.id,
                token_hash=new_hash,
                expires_at=new_expires_at,
            )
        )

        access_token = create_access_token(
            subject=user.id,
            extra_claims={
                "aud": ADMIN_TOKEN_AUDIENCE,
                "portal": "ADMIN",
                "roles": auth_ctx.global_roles,
            },
        )
        await db.commit()

        return {
            "access_token": access_token,
            "refresh_token": new_raw_refresh,
            "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "primary_portal": "ADMIN",
            "next_route": next_route,
            "admin": {
                "id": user.id,
                "email": user.email,
                "account_status": user.account_status,
                "primary_portal": "ADMIN",
                "next_route": next_route,
                "roles": auth_ctx.global_roles,
                "permissions": auth_ctx.global_permissions,
                "created_at": user.created_at,
            },
        }

    @staticmethod
    async def logout(db: AsyncSession, admin_user: User, raw_refresh_token: str) -> None:
        token_hash = hash_refresh_token(raw_refresh_token)
        stmt = select(RefreshToken).where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.user_id == admin_user.id,
            RefreshToken.revoked_at.is_(None),
        )
        stored_token = (await db.execute(stmt)).scalar_one_or_none()
        if stored_token:
            stored_token.revoked_at = datetime.now(timezone.utc)

        await cache_delete_pattern(f"auth:perm:{admin_user.id}:*")
        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action="ADMIN_LOGOUT",
            resource_type="AUTH",
            resource_id=admin_user.id,
        )
        await db.commit()

    @staticmethod
    async def get_admin_profile(db: AsyncSession, admin_user: User) -> dict:
        auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=admin_user.id)
        next_route = AdminAuthService._compute_next_route(auth_ctx.global_roles)
        return {
            "id": admin_user.id,
            "email": admin_user.email,
            "account_status": admin_user.account_status,
            "primary_portal": "ADMIN",
            "next_route": next_route,
            "roles": auth_ctx.global_roles,
            "permissions": auth_ctx.global_permissions,
            "created_at": admin_user.created_at,
        }

    @staticmethod
    async def request_password_reset(db: AsyncSession, email: str, client_ip: str) -> None:
        normalized_email = email.strip().lower()
        try:
            code = await issue_password_reset_otp(
                email=normalized_email,
                client_ip=client_ip,
                portal="admin",
            )
        except ValueError as exc:
            raise Works24Exception(message=str(exc), status_code=429, code="RATE_LIMITED") from exc

        user = (await db.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()
        if user and user.account_status == "ACTIVE" and code:
            auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
            if AdminAuthService._has_admin_portal_access(auth_ctx.global_roles):
                _fire_and_forget_admin_email(
                    send_password_reset_otp_email(
                        to_email=normalized_email,
                        code=code,
                        portal_label="Works24 Admin Console",
                    )
                )
                await log_audit_event(
                    db=db,
                    actor_user_id=user.id,
                    action="ADMIN_PASSWORD_RESET_REQUESTED",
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
                portal="admin",
            )
        except ValueError as exc:
            user = (await db.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()
            if user:
                await log_audit_event(
                    db=db,
                    actor_user_id=user.id,
                    action="ADMIN_PASSWORD_RESET_OTP_LOCKED",
                    resource_type="AUTH",
                    resource_id=user.id,
                )
                await db.commit()
            raise Works24Exception(message=str(exc), status_code=429, code="OTP_LOCKED") from exc

        if not reset_token:
            raise Works24Exception(
                message="That verification code is incorrect or has expired. Please request a fresh code.",
                status_code=400,
                code="INVALID_RESET_OTP",
            )
        return reset_token

    @staticmethod
    async def reset_password(
        db: AsyncSession,
        payload: AdminResetPasswordRequest,
        client_ip: str,
    ) -> None:
        try:
            payload.validate_match()
        except ValueError as exc:
            raise Works24Exception(message=str(exc), status_code=400, code="PASSWORD_MISMATCH") from exc

        email = await consume_password_reset_token(raw_token=payload.reset_token, portal="admin")
        if not email:
            raise Works24Exception(
                message="Your reset token has expired or already been used. Please start a new password reset.",
                status_code=400,
                code="INVALID_RESET_TOKEN",
            )

        stmt = (
            select(User, UserCredential)
            .join(UserCredential, UserCredential.user_id == User.id)
            .where(User.email == email)
        )
        row = (await db.execute(stmt)).first()
        if not row:
            raise InvalidCredentialsError("We couldn't find a staff account matching that email.")

        user, credential = row
        if user.account_status != "ACTIVE":
            raise AccountSuspendedError()

        auth_ctx = await PermissionService.get_user_authorization_context(db=db, user_id=user.id)
        if not AdminAuthService._has_admin_portal_access(auth_ctx.global_roles):
            raise PermissionDeniedError("Access restricted to authorized Works24 Admin and Support Staff.")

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
            action="ADMIN_PASSWORD_RESET_COMPLETED",
            resource_type="AUTH",
            resource_id=user.id,
        )
        await db.commit()

        _fire_and_forget_admin_email(
            send_password_changed_alert_email(
                to_email=user.email,
                changed_at_utc=now.strftime("%Y-%m-%d %H:%M:%S UTC"),
                masked_ip=mask_ip_address(client_ip),
                portal_label="Works24 Admin Console",
            )
        )