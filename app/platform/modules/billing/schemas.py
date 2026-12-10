from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field


class GstDetailsInput(BaseModel):
    has_gst: bool = False
    gstin: str | None = Field(default=None, max_length=15)
    legal_business_name: str | None = Field(default=None, max_length=255)
    address_line_1: str = Field(..., min_length=3, max_length=255)
    address_line_2: str | None = Field(default=None, max_length=255)
    city: str = Field(..., min_length=2, max_length=120)
    state: str = Field(..., min_length=2, max_length=120)
    state_code: str | None = Field(default=None, max_length=4)
    pincode: str = Field(..., min_length=5, max_length=12)


class CheckoutQuoteRequest(BaseModel):
    plan_code: str
    billing_cycle: Literal["TRIAL", "MONTHLY", "ANNUAL"] = "MONTHLY"
    coupon_code: str | None = None
    buyer_state_code: str | None = None
    has_gst: bool = False


class CreateCheckoutOrderRequest(BaseModel):
    plan_code: str
    billing_cycle: Literal["TRIAL", "MONTHLY", "ANNUAL"] = "MONTHLY"
    coupon_code: str | None = None
    gst_details: GstDetailsInput


class BillingStatusResponse(BaseModel):
    company_id: UUID
    entitlement_state: Literal["TRIAL_ACTIVE", "TRIAL_EXPIRED", "ACTIVE", "NO_PLAN"]
    is_locked: bool
    lock_message: str | None = None
    eligible_for_trial: bool
    plan_code: str | None = None
    plan_name: str | None = None
    is_trial: bool = False
    trial_ends_at: datetime | None = None
    current_period_end: datetime | None = None
    job_credits_balance: int = 0
    resume_credits_balance: int = 0
    gst_profile: dict | None = None