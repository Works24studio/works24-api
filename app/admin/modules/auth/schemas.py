from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field
from pydantic import field_validator
from app.core.security import validate_password_strength

class AdminLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)


class AdminRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20)


class AdminLogoutRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20)


class AdminProfileSummary(BaseModel):
    id: UUID
    email: EmailStr
    account_status: str
    roles: list[str]
    permissions: list[str]
    created_at: datetime


class AdminTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    admin: AdminProfileSummary

class AdminForgotPasswordRequest(BaseModel):
    email: EmailStr


class AdminForgotPasswordVerifyOtpRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class AdminResetPasswordVerifyResponse(BaseModel):
    reset_token: str
    expires_in_seconds: int = 600
    message: str = "Admin OTP verified. Submit your new password within 10 minutes."


class AdminResetPasswordRequest(BaseModel):
    reset_token: str = Field(..., min_length=20)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_strength(cls, v: str) -> str:
        return validate_password_strength(v)

    def validate_match(self) -> None:
        if self.new_password != self.confirm_password:
            raise ValueError("New password and confirm password do not match.")