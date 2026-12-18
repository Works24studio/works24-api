from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import (
    AccountSuspendedError,
    EmployerRegistrationRequiredError,
    InvalidCredentialsError,
    PermissionDeniedError,
)
from app.core.redis import cache_get_json, cache_set_json
from app.core.security import decode_access_token
from app.shared.models.company import CompanyMember
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode
from app.shared.rbac.service import PermissionService

platform_bearer = HTTPBearer(auto_error=False)
PLATFORM_TOKEN_AUDIENCE = "works24-platform"


@dataclass
class CompanyScopedPrincipal:
    user: User
    company_id: UUID


async def get_current_platform_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(platform_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials or not credentials.credentials:
        raise InvalidCredentialsError("Please sign in to continue.")

    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("aud") != PLATFORM_TOKEN_AUDIENCE:
            raise PermissionDeniedError(
                "Please sign in through the Works24 Candidate or Employer portal."
            )
        user_id = UUID(payload["sub"])
    except PermissionDeniedError:
        raise
    except (ValueError, TypeError) as exc:
        raise InvalidCredentialsError(
            "Your session has expired. Please sign in again."
        ) from exc

    status_cache_key = f"auth:user_status:{user_id}"
    cached_status = await cache_get_json(status_cache_key)
    if cached_status == "SUSPENDED":
        raise AccountSuspendedError()

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user:
        raise InvalidCredentialsError(
            "We couldn't find your account. Please sign in again."
        )

    await cache_set_json(status_cache_key, user.account_status, ttl_seconds=60)

    if user.account_status != "ACTIVE":
        raise AccountSuspendedError()

    return user


async def get_optional_platform_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(platform_bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Returns the authenticated platform User if a valid bearer token is provided, else None."""
    if not credentials or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("aud") != PLATFORM_TOKEN_AUDIENCE:
            return None
        user_id = UUID(payload["sub"])
    except Exception:
        return None

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user or user.account_status != "ACTIVE":
        return None
    return user


def require_candidate_permission(permission: PermissionCode) -> Callable:
    async def _guard(
        user: User = Depends(get_current_platform_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        perm_cache_key = f"auth:perm:{user.id}:global:{permission.value}"
        cached_perm = await cache_get_json(perm_cache_key)
        if cached_perm is True:
            return user

        allowed = await PermissionService.has_permission(
            db=db,
            user_id=user.id,
            permission_code=permission.value,
            company_id=None,
        )
        if not allowed:
            raise PermissionDeniedError(
                "Your account doesn't have access to this job seeker feature."
            )

        await cache_set_json(perm_cache_key, True, ttl_seconds=60)
        return user

    return _guard


def require_company_permission(permission: PermissionCode) -> Callable:
    async def _guard(
        user: User = Depends(get_current_platform_user),
        x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
        db: AsyncSession = Depends(get_db),
    ) -> CompanyScopedPrincipal:
        if not x_company_id:
            has_any_company = (
                await db.execute(
                    select(CompanyMember.id)
                    .where(
                        CompanyMember.user_id == user.id,
                        CompanyMember.membership_status == "ACTIVE",
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not has_any_company:
                raise EmployerRegistrationRequiredError()
            raise PermissionDeniedError(
                "Please select your active company or agency workspace to continue."
            )

        try:
            company_uuid = UUID(x_company_id)
        except ValueError as exc:
            raise PermissionDeniedError(
                "The selected company workspace ID isn't valid."
            ) from exc

        perm_cache_key = f"auth:perm:{user.id}:{company_uuid}:{permission.value}"
        cached_perm = await cache_get_json(perm_cache_key)
        if cached_perm is True:
            return CompanyScopedPrincipal(user=user, company_id=company_uuid)

        allowed = await PermissionService.has_permission(
            db=db,
            user_id=user.id,
            permission_code=permission.value,
            company_id=company_uuid,
        )
        if not allowed:
            has_any_company = (
                await db.execute(
                    select(CompanyMember.id)
                    .where(
                        CompanyMember.user_id == user.id,
                        CompanyMember.membership_status == "ACTIVE",
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not has_any_company:
                raise EmployerRegistrationRequiredError()
            raise PermissionDeniedError(
                "You don't have permission for this action in the selected workspace."
            )

        await cache_set_json(perm_cache_key, True, ttl_seconds=60)
        return CompanyScopedPrincipal(user=user, company_id=company_uuid)

    return _guard


def require_active_billing_entitlement(permission: PermissionCode) -> Callable:
    """
    Combines company-scoped RBAC with server-enforced billing entitlement.
    Blocks expired trials/plans or workspaces without an active plan (HTTP 402).
    """
    company_guard = require_company_permission(permission)

    async def _guard(
        principal: CompanyScopedPrincipal = Depends(company_guard),
        db: AsyncSession = Depends(get_db),
    ) -> CompanyScopedPrincipal:
        from app.platform.modules.billing.service import PlatformBillingService

        await PlatformBillingService.assert_company_entitlement_active(
            db=db,
            company_id=principal.company_id,
        )
        return principal

    return _guard