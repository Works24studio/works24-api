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
from app.core.redis import cache_get_json, cache_set_json
from app.core.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    from app.shared.models.user import User

    if not credentials or not credentials.credentials:
        raise InvalidCredentialsError("Please sign in to continue.")

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise InvalidCredentialsError("Your session has expired. Please sign in again.") from exc

    status_cache_key = f"auth:user_status:{user_id}"
    cached_status = await cache_get_json(status_cache_key)
    if cached_status == "SUSPENDED":
        raise AccountSuspendedError()

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise InvalidCredentialsError("We couldn't find your account. Please sign in again.")

    await cache_set_json(status_cache_key, user.account_status, ttl_seconds=60)

    if user.account_status != "ACTIVE":
        raise AccountSuspendedError()

    return user


def require_permission(
    permission_code: str,
    company_scoped: bool = False,
) -> Callable:
    async def _permission_dependency(
        current_user=Depends(get_current_user),
        x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
        db: AsyncSession = Depends(get_db),
    ):
        from app.shared.models.rbac import Permission, Role, RolePermission, UserRoleAssignment

        scope_key = "global"
        company_uuid: UUID | None = None

        if company_scoped:
            if not x_company_id:
                raise PermissionDeniedError("Please select an active company workspace to continue.")
            try:
                company_uuid = UUID(x_company_id)
                scope_key = str(company_uuid)
            except ValueError as exc:
                raise PermissionDeniedError("Invalid company workspace identifier.") from exc

        cache_key = f"auth:perm:{current_user.id}:{scope_key}:{permission_code}"
        cached = await cache_get_json(cache_key)
        if cached is True:
            return current_user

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

        if company_scoped and company_uuid is not None:
            query = query.where(
                (UserRoleAssignment.company_id == company_uuid)
                | (UserRoleAssignment.company_id.is_(None))
            )

        result = await db.execute(query.limit(1))
        if not result.scalar_one_or_none():
            raise PermissionDeniedError("You don't have permission to access this feature.")

        await cache_set_json(cache_key, True, ttl_seconds=60)
        return current_user

    return _permission_dependency