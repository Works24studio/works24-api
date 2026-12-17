from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.database import get_db
from app.core.middleware import _get_client_ip
from app.platform.modules.auth.schemas import (
    CandidateRegisterRequest,
    DeleteOwnAccountRequest,
    EmployerRegisterRequest,
    ForgotPasswordRequest,
    ForgotPasswordVerifyOtpRequest,
    PlatformLoginRequest,
    PlatformLogoutRequest,
    PlatformRefreshRequest,
    PlatformTokenResponse,
    PlatformUserSummary,
    ResetPasswordRequest,
    ResetPasswordVerifyResponse,
    RoleSwitchRequest,
    SendOtpRequest,
    TourPreferencesUpdateRequest,
    TourStateUpdateRequest,
    VerifyOtpRequest,
)
from app.platform.modules.auth.service import PlatformAuthService
from app.shared.guards.platform_guard import get_current_platform_user
from app.shared.models.user import User

router = APIRouter(prefix="/auth", tags=["Platform Auth (Candidate & Employer)"])


@router.post("/otp/send", status_code=status.HTTP_200_OK)
async def send_verification_otp(payload: SendOtpRequest):
    await PlatformAuthService.send_otp(
        email=payload.email,
        purpose=payload.purpose,
        recipient_name=payload.recipient_name,
    )
    return {"message": "We've sent a 6-digit verification code to your email. It expires in 10 minutes."}


@router.post("/otp/verify", status_code=status.HTTP_200_OK)
async def verify_email_otp(
    payload: VerifyOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    await PlatformAuthService.verify_otp(
        db=db,
        email=payload.email,
        code=payload.code,
        purpose=payload.purpose,
    )
    return {"verified": True, "message": "Your email address has been verified."}


@router.post(
    "/register/candidate",
    response_model=PlatformTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_candidate(
    payload: CandidateRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.register_candidate(db=db, payload=payload)


@router.post(
    "/register/employer",
    response_model=PlatformTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_employer(
    payload: EmployerRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.register_employer(db=db, payload=payload)


@router.post("/login", response_model=PlatformTokenResponse, status_code=status.HTTP_200_OK)
async def platform_login(
    payload: PlatformLoginRequest,
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.login(
        db=db,
        email=payload.email,
        password=payload.password,
    )


@router.post("/switch-role", response_model=PlatformTokenResponse, status_code=status.HTTP_200_OK)
async def switch_platform_role(
    payload: RoleSwitchRequest,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.switch_role(
        db=db,
        user=current_user,
        target_role=payload.target_role,
        company_id=payload.company_id,
    )


@router.post("/refresh", response_model=PlatformTokenResponse, status_code=status.HTTP_200_OK)
async def platform_refresh(
    payload: PlatformRefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.refresh_session(
        db=db,
        raw_refresh_token=payload.refresh_token,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def platform_logout(
    payload: PlatformLogoutRequest,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    await PlatformAuthService.logout(
        db=db,
        user=current_user,
        raw_refresh_token=payload.refresh_token,
    )


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def platform_forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await PlatformAuthService.request_password_reset(
        db=db,
        email=payload.email,
        client_ip=_get_client_ip(request),
    )
    return {
        "message": "If an active account is linked to this email, we've sent a 6-digit password reset code."
    }


@router.post(
    "/forgot-password/verify-otp",
    response_model=ResetPasswordVerifyResponse,
    status_code=status.HTTP_200_OK,
)
async def platform_verify_forgot_password_otp(
    payload: ForgotPasswordVerifyOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    reset_token = await PlatformAuthService.verify_password_reset_otp(
        db=db,
        email=payload.email,
        code=payload.code,
    )
    return ResetPasswordVerifyResponse(reset_token=reset_token)


@router.post("/reset-password", status_code=status.HTTP_200_OK)
async def platform_reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await PlatformAuthService.reset_password(
        db=db,
        payload=payload,
        client_ip=_get_client_ip(request),
    )
    return {"message": "Your password has been updated. Please sign in with your new password."}


@router.get("/me", response_model=PlatformUserSummary, status_code=status.HTTP_200_OK)
async def platform_me(
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.get_user_summary(db=db, user=current_user)


@router.patch("/tours/{tour_id}", status_code=status.HTTP_200_OK)
async def update_platform_tour_state(
    tour_id: str,
    payload: TourStateUpdateRequest,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    tours = dict(current_user.onboarding_tours_json or {})
    tours[tour_id[:80]] = {
        "status": payload.status,
        "last_step": payload.last_step,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    current_user.onboarding_tours_json = tours
    flag_modified(current_user, "onboarding_tours_json")
    await db.commit()
    return {
        "tours_enabled": current_user.tours_enabled,
        "onboarding_tours": tours,
    }


@router.patch("/tours-preferences", status_code=status.HTTP_200_OK)
async def update_platform_tour_preferences(
    payload: TourPreferencesUpdateRequest,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    current_user.tours_enabled = payload.tours_enabled
    await db.commit()
    return {
        "tours_enabled": current_user.tours_enabled,
        "onboarding_tours": current_user.onboarding_tours_json or {},
    }


@router.delete("/account", status_code=status.HTTP_200_OK)
async def delete_own_platform_account(
    payload: DeleteOwnAccountRequest,
    current_user: User = Depends(get_current_platform_user),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformAuthService.delete_own_account(
        db=db,
        user=current_user,
        password=payload.password,
        confirmation_text=payload.confirmation_text,
        reason=payload.reason,
    )