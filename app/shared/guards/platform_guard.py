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
    InvalidCredentialsError,
    PermissionDeniedError,
)
from app.core.security import decode_access_token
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
        raise InvalidCredentialsError("Missing platform authentication token.")

    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("aud") != PLATFORM_TOKEN_AUDIENCE:
            raise PermissionDeniedError("Invalid token audience for Platform Portal.")
        user_id = UUID(payload["sub"])
    except PermissionDeniedError:
        raise
    except (ValueError, TypeError) as exc:
        raise InvalidCredentialsError("Invalid or expired platform token.") from exc

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise InvalidCredentialsError("User account not found.")

    if user.account_status != "ACTIVE":
        raise AccountSuspendedError()

    return user


def require_candidate_permission(permission: PermissionCode) -> Callable:
    async def _guard(
        user: User = Depends(get_current_platform_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        allowed = await PermissionService.has_permission(
            db=db,
            user_id=user.id,
            permission_code=permission.value,
            company_id=None,
        )
        if not allowed:
            raise PermissionDeniedError(f"Candidate permission required: {permission.value}")
        return user

    return _guard


def require_company_permission(permission: PermissionCode) -> Callable:
    async def _guard(
        user: User = Depends(get_current_platform_user),
        x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
        db: AsyncSession = Depends(get_db),
    ) -> CompanyScopedPrincipal:
        if not x_company_id:
            raise PermissionDeniedError("X-Company-ID header is required for employer operations.")
        try:
            company_uuid = UUID(x_company_id)
        except ValueError as exc:
            raise PermissionDeniedError("Invalid X-Company-ID header format.") from exc

        allowed = await PermissionService.has_permission(
            db=db,
            user_id=user.id,
            permission_code=permission.value,
            company_id=company_uuid,
        )
        if not allowed:
            raise PermissionDeniedError(
                f"Missing company permission '{permission.value}' for company {company_uuid}."
            )
        return CompanyScopedPrincipal(user=user, company_id=company_uuid)

    return _guard