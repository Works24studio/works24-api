from typing import Literal
from pydantic import BaseModel, EmailStr, Field, field_validator


class InternalStaffCreateRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    role_name: Literal["SUPPORT_AGENT", "SUPPORT_LEAD", "SUPER_ADMIN"] = "SUPPORT_AGENT"


class InternalStaffRoleUpdateRequest(BaseModel):
    role_name: Literal["SUPPORT_AGENT", "SUPPORT_LEAD", "SUPER_ADMIN"]


class UserAccountStatusUpdateRequest(BaseModel):
    account_status: Literal["ACTIVE", "SUSPENDED"]
    reason: str = Field(..., min_length=5, max_length=500, description="Mandatory reason for suspension or reinstatement.")

    @field_validator("reason")
    @classmethod
    def check_non_empty_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Please provide a clear reason (at least 5 characters).")
        return cleaned


class RevokeSuspensionRequest(BaseModel):
    reason: str = Field(
        default="Suspension revoked by administrator.",
        min_length=5,
        max_length=500,
    )

    @field_validator("reason")
    @classmethod
    def check_non_empty_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Please provide a clear reason for revoking the suspension.")
        return cleaned


class PermanentUserDeleteRequest(BaseModel):
    confirm_email: EmailStr
    reason: str = Field(..., min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def check_non_empty_reason(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 8:
            raise ValueError("Please provide a detailed data-retention/compliance reason (at least 8 characters).")
        return cleaned