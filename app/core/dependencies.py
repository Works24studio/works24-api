from collections.abc import Callable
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

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    from app.shared.models.user import User

    if not credentials or not credentials.credentials:
        raise InvalidCredentialsError("Missing authentication token.")

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise InvalidCredentialsError("Invalid or expired authentication token.") from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise InvalidCredentialsError("User account not found.")

    if user.account_status != "ACTIVE":
        raise AccountSuspendedError()

    return user


def require_permission(
    permission_code: str,
    company_scoped: bool = False,
) -> Callable:
    """
    Validates that the authenticated user holds `permission_code` via
    USER_ROLE_ASSIGNMENTS -> ROLES -> ROLE_PERMISSIONS -> PERMISSIONS.
    If company_scoped=True, requires `X-Company-ID` header matching USER_ROLE_ASSIGNMENTS.company_id
    (or a global SUPER_ADMIN role where company_id IS NULL).
    """

    async def _permission_dependency(
        current_user=Depends(get_current_user),
        x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
        db: AsyncSession = Depends(get_db),
    ):
        from app.shared.models.rbac import Permission, Role, RolePermission, UserRoleAssignment

        query = (
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(Role, Role.id == RolePermission.role_id)
            .join(UserRoleAssignment, UserRoleAssignment.role_id == Role.id)
            .where(
                UserRoleAssignment.user_id == current_user.id,
                Permission.code == permission_code,
            )
        )

        if company_scoped:
            if not x_company_id:
                raise PermissionDeniedError("X-Company-ID header is required for this operation.")
            try:
                company_uuid = UUID(x_company_id)
            except ValueError as exc:
                raise PermissionDeniedError("Invalid X-Company-ID format.") from exc

            query = query.where(
                (UserRoleAssignment.company_id == company_uuid)
                | (UserRoleAssignment.company_id.is_(None))
            )

        result = await db.execute(query.limit(1))
        if not result.scalar_one_or_none():
            raise PermissionDeniedError(f"Missing required permission: {permission_code}")

        return current_user

    return _permission_dependency