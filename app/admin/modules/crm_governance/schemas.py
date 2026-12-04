from typing import Literal
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field


class InternalStaffCreateRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    role_name: Literal["SUPPORT_AGENT", "SUPPORT_LEAD", "SUPER_ADMIN"] = "SUPPORT_AGENT"


class InternalStaffRoleUpdateRequest(BaseModel):
    role_name: Literal["SUPPORT_AGENT", "SUPPORT_LEAD", "SUPER_ADMIN"]


class UserAccountStatusUpdateRequest(BaseModel):
    account_status: Literal["ACTIVE", "SUSPENDED"]
    reason: str = Field(..., min_length=8, max_length=500)