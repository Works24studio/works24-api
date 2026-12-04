from app.shared.guards.admin_guard import get_current_admin, require_admin_permission
from app.shared.guards.platform_guard import (
    get_current_platform_user,
    require_candidate_permission,
    require_company_permission,
)

__all__ = [
    "get_current_admin",
    "require_admin_permission",
    "get_current_platform_user",
    "require_candidate_permission",
    "require_company_permission",
]