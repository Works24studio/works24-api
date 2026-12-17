from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.admin.modules.auth.schemas import (
    AdminForgotPasswordRequest,
    AdminForgotPasswordVerifyOtpRequest,
    AdminLoginRequest,
    AdminLogoutRequest,
    AdminProfileSummary,
    AdminRefreshRequest,
    AdminResetPasswordRequest,
    AdminResetPasswordVerifyResponse,
    AdminTokenResponse,
    TourPreferencesUpdateRequest,
    TourStateUpdateRequest,
)
from app.admin.modules.auth.service import AdminAuthService
from app.core.database import get_db
from app.core.middleware import _get_client_ip
from app.shared.guards.admin_guard import get_current_admin
from app.shared.models.user import User

router = APIRouter(prefix="/auth", tags=["Admin Auth"])


@router.post("/login", response_model=AdminTokenResponse, status_code=status.HTTP_200_OK)
async def admin_login(
    payload: AdminLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    return await AdminAuthService.login(
        db=db,
        email=payload.email,
        password=payload.password,
        client_ip=_get_client_ip(request),
    )


@router.post("/refresh", response_model=AdminTokenResponse, status_code=status.HTTP_200_OK)
async def admin_refresh_token(
    payload: AdminRefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AdminAuthService.refresh_session(
        db=db,
        raw_refresh_token=payload.refresh_token,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def admin_logout(
    payload: AdminLogoutRequest,
    current_admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    await AdminAuthService.logout(
        db=db,
        admin_user=current_admin,
        raw_refresh_token=payload.refresh_token,
    )


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def admin_forgot_password(
    payload: AdminForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await AdminAuthService.request_password_reset(
        db=db,
        email=payload.email,
        client_ip=_get_client_ip(request),
    )
    return {
        "message": "If an active staff account is linked to this email, we've sent a 6-digit reset code."
    }


@router.post(
    "/forgot-password/verify-otp",
    response_model=AdminResetPasswordVerifyResponse,
    status_code=status.HTTP_200_OK,
)
async def admin_verify_forgot_password_otp(
    payload: AdminForgotPasswordVerifyOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    reset_token = await AdminAuthService.verify_password_reset_otp(
        db=db,
        email=payload.email,
        code=payload.code,
    )
    return AdminResetPasswordVerifyResponse(reset_token=reset_token)


@router.post("/reset-password", status_code=status.HTTP_200_OK)
async def admin_reset_password(
    payload: AdminResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await AdminAuthService.reset_password(
        db=db,
        payload=payload,
        client_ip=_get_client_ip(request),
    )
    return {"message": "Your staff password has been updated. Please sign in with your new password."}


@router.get("/me", response_model=AdminProfileSummary, status_code=status.HTTP_200_OK)
async def admin_me(
    current_admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await AdminAuthService.get_admin_profile(db=db, admin_user=current_admin)


@router.patch("/tours/{tour_id}", status_code=status.HTTP_200_OK)
async def update_admin_tour_state(
    tour_id: str,
    payload: TourStateUpdateRequest,
    current_admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    tours = dict(current_admin.onboarding_tours_json or {})
    tours[tour_id[:80]] = {
        "status": payload.status,
        "last_step": payload.last_step,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    current_admin.onboarding_tours_json = tours
    flag_modified(current_admin, "onboarding_tours_json")
    await db.commit()
    return {
        "tours_enabled": current_admin.tours_enabled,
        "onboarding_tours": tours,
    }


@router.patch("/tours-preferences", status_code=status.HTTP_200_OK)
async def update_admin_tour_preferences(
    payload: TourPreferencesUpdateRequest,
    current_admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    current_admin.tours_enabled = payload.tours_enabled
    await db.commit()
    return {
        "tours_enabled": current_admin.tours_enabled,
        "onboarding_tours": current_admin.onboarding_tours_json or {},
    }