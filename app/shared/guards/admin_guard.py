from collections.abc import Callable
from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import (
    AccountSuspendedError,
    InvalidCredentialsError,
    PermissionDeniedError,
)
from app.core.redis import cache_get_json, cache_set_json
from app.core.security import decode_access_token
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode, RoleName
from app.shared.rbac.service import PermissionService

admin_bearer = HTTPBearer(auto_error=False)
ADMIN_TOKEN_AUDIENCE = "works24-admin"
ADMIN_PORTAL_ROLES = (
    RoleName.SUPER_ADMIN.value,
    RoleName.SUPPORT_LEAD.value,
    RoleName.SUPPORT_AGENT.value,
)


async def get_current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(admin_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials or not credentials.credentials:
        raise InvalidCredentialsError("Please sign in to the Works24 Admin Console to continue.")

    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("aud") != ADMIN_TOKEN_AUDIENCE:
            raise PermissionDeniedError("This session isn't valid for the Admin Console. Please sign in with a staff account.")
        user_id = UUID(payload["sub"])
    except PermissionDeniedError:
        raise
    except (ValueError, TypeError) as exc:
        raise InvalidCredentialsError("Your admin session has expired. Please sign in again.") from exc

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise InvalidCredentialsError("We couldn't find that admin account. Please sign in again.")

    if user.account_status != "ACTIVE":
        raise AccountSuspendedError()

    role_cache_key = f"guard:admin_staff:{user.id}"
    cached_staff = await cache_get_json(role_cache_key)
    if cached_staff is not True:
        is_admin_staff = (
            await db.execute(
                select(UserRoleAssignment.id)
                .join(Role, Role.id == UserRoleAssignment.role_id)
                .where(
                    UserRoleAssignment.user_id == user.id,
                    UserRoleAssignment.company_id.is_(None),
                    Role.name.in_(ADMIN_PORTAL_ROLES),
                )
                .limit(1)
            )
        ).scalar_one_or_none()

        if not is_admin_staff:
            raise PermissionDeniedError("Access is restricted to authorized Works24 Admin and Support Staff.")
        await cache_set_json(role_cache_key, True, ttl_seconds=60)

    return user


def require_admin_permission(permission: PermissionCode) -> Callable:
    async def _guard(
        admin_user: User = Depends(get_current_admin),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        perm_cache_key = f"auth:perm:{admin_user.id}:global:{permission.value}"
        cached_perm = await cache_get_json(perm_cache_key)
        if cached_perm is True:
            return admin_user

        allowed = await PermissionService.has_permission(
            db=db,
            user_id=admin_user.id,
            permission_code=permission.value,
            company_id=None,
        )
        if not allowed:
            raise PermissionDeniedError("You don't have permission to perform this admin action.")

        await cache_set_json(perm_cache_key, True, ttl_seconds=60)
        return admin_user

    return _guard