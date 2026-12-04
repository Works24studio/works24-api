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
        raise InvalidCredentialsError("Missing admin authentication token.")

    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("aud") != ADMIN_TOKEN_AUDIENCE:
            raise PermissionDeniedError("Invalid token audience for Admin Portal.")
        user_id = UUID(payload["sub"])
    except PermissionDeniedError:
        raise
    except (ValueError, TypeError) as exc:
        raise InvalidCredentialsError("Invalid or expired admin token.") from exc

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise InvalidCredentialsError("Admin account not found.")

    if user.account_status != "ACTIVE":
        raise AccountSuspendedError()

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
        raise PermissionDeniedError("Access denied. Admin or Support Staff privileges required.")

    return user


def require_admin_permission(permission: PermissionCode) -> Callable:
    async def _guard(
        admin_user: User = Depends(get_current_admin),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        allowed = await PermissionService.has_permission(
            db=db,
            user_id=admin_user.id,
            permission_code=permission.value,
            company_id=None,
        )
        if not allowed:
            raise PermissionDeniedError(f"Missing admin permission: {permission.value}")
        return admin_user

    return _guard