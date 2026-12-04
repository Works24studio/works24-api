# app/platform/modules/auth/__init__.py
from app.platform.modules.auth.router import router as platform_auth_router

__all__ = ["platform_auth_router"]