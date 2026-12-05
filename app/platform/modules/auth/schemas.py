from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field, field_validator
from app.core.security import validate_password_strength


class SendOtpRequest(BaseModel):
    email: EmailStr
    purpose: Literal["verify_email", "reset_password"] = "verify_email"
    recipient_name: str = Field(default="there", max_length=100)


class VerifyOtpRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")
    purpose: Literal["verify_email", "reset_password"] = "verify_email"


class CandidateRegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return validate_password_strength(v)


class EmployerRegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    work_email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    password: str = Field(..., min_length=8, max_length=128)
    account_type: Literal["DIRECT_EMPLOYER", "RECRUITMENT_AGENCY"]
    organisation_name: str = Field(..., min_length=2, max_length=255)
    is_authorized: bool = Field(..., description="Must be True to create an employer or agency account.")

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return validate_password_strength(v)


class PlatformLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)


class PlatformRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20)


class PlatformLogoutRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20)


class CompanyWorkspaceItem(BaseModel):
    company_id: UUID
    company_name: str
    account_type: str
    verification_status: str
    roles: list[str]
    permissions: list[str]


class PlatformUserSummary(BaseModel):
    id: UUID
    email: EmailStr
    phone: str | None
    account_status: str
    is_verified: bool
    candidate_profile_id: UUID | None
    full_name: str | None
    primary_portal: Literal["CANDIDATE", "EMPLOYER"] = "CANDIDATE"
    active_company_id: str | None = None
    next_route: str = "/candidate/home"
    global_roles: list[str]
    global_permissions: list[str]
    companies: list[CompanyWorkspaceItem]
    created_at: datetime


class PlatformTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    primary_portal: Literal["CANDIDATE", "EMPLOYER"] = "CANDIDATE"
    active_company_id: str | None = None
    next_route: str = "/candidate/home"
    user: PlatformUserSummary


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordVerifyOtpRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class ResetPasswordVerifyResponse(BaseModel):
    reset_token: str
    expires_in_seconds: int = 600
    message: str = "Code verified. You have 10 minutes to set your new password."


class ResetPasswordRequest(BaseModel):
    reset_token: str = Field(..., min_length=20)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_strength(cls, v: str) -> str:
        return validate_password_strength(v)

    def validate_match(self) -> None:
        if self.new_password != self.confirm_password:
            raise ValueError("Your new password and confirmation password don't match.")