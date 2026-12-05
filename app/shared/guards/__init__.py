from app.shared.guards.admin_guard import (
    ADMIN_PORTAL_ROLES,
    ADMIN_TOKEN_AUDIENCE,
    get_current_admin,
    require_admin_permission,
)
from app.shared.guards.platform_guard import (
    PLATFORM_TOKEN_AUDIENCE,
    CompanyScopedPrincipal,
    get_current_platform_user,
    require_candidate_permission,
    require_company_permission,
)

__all__ = [
    "ADMIN_PORTAL_ROLES",
    "ADMIN_TOKEN_AUDIENCE",
    "get_current_admin",
    "require_admin_permission",
    "PLATFORM_TOKEN_AUDIENCE",
    "CompanyScopedPrincipal",
    "get_current_platform_user",
    "require_candidate_permission",
    "require_company_permission",
]