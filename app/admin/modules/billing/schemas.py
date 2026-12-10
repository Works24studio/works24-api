from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class AdminPlanCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=100)
    tagline: str | None = Field(default=None, max_length=255)
    price_monthly_inr: Decimal = Field(..., ge=Decimal("0.00"), le=Decimal("1000000.00"))
    price_annual_inr: Decimal = Field(..., ge=Decimal("0.00"), le=Decimal("10000000.00"))
    trial_days: int = Field(default=0, ge=0, le=90)
    job_post_credits: int = Field(default=0, ge=0, le=100000)
    resume_unlock_credits: int = Field(default=0, ge=0, le=500000)
    validity_days: int = Field(default=30, ge=1, le=3650)
    features_json: list[str] = Field(default_factory=list, max_length=30)
    is_popular: bool = False
    is_active: bool = True
    sort_order: int = Field(default=10, ge=0, le=1000)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, v: str) -> str:
        cleaned = v.strip().upper().replace(" ", "_")
        if not cleaned.replace("_", "").isalnum():
            raise ValueError("Plan code must contain only letters, numbers, and underscores.")
        return cleaned


class AdminPlanUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    tagline: str | None = Field(default=None, max_length=255)
    price_monthly_inr: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("1000000.00"))
    price_annual_inr: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("10000000.00"))
    trial_days: int | None = Field(default=None, ge=0, le=90)
    job_post_credits: int | None = Field(default=None, ge=0, le=100000)
    resume_unlock_credits: int | None = Field(default=None, ge=0, le=500000)
    validity_days: int | None = Field(default=None, ge=1, le=3650)
    features_json: list[str] | None = Field(default=None, max_length=30)
    is_popular: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)


class AdminSubscriptionActionRequest(BaseModel):
    action: Literal["EXTEND_DAYS", "ACTIVATE", "CANCEL", "SEND_REMINDER"]
    extend_days: int | None = Field(default=None, ge=1, le=365)
    reason: str = Field(..., min_length=3, max_length=300)


class AdminGstReviewRequest(BaseModel):
    decision: Literal["VERIFIED", "REJECTED"]
    rejection_reason: str | None = Field(default=None, max_length=500)
    auto_refund_paid_b2b_orders: bool = True


class AdminRefundRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)
    revoke_subscription_and_credits: bool = True


class AdminCreditAdjustRequest(BaseModel):
    credit_type: Literal["JOB_CREDIT", "RESUME_CREDIT"]
    delta: int = Field(..., ge=-100000, le=100000)
    reason: str = Field(..., min_length=3, max_length=255)

    @field_validator("delta")
    @classmethod
    def non_zero_delta(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Credit adjustment delta cannot be zero.")
        return v


class AdminCouponCreateRequest(BaseModel):
    code: str = Field(..., min_length=3, max_length=40)
    description: str | None = Field(default=None, max_length=255)
    discount_type: Literal["PERCENT", "FLAT_INR"] = "PERCENT"
    discount_value: Decimal = Field(..., gt=Decimal("0.00"), le=Decimal("100000.00"))
    max_discount_inr: Decimal | None = Field(default=None, gt=Decimal("0.00"), le=Decimal("100000.00"))
    min_order_inr: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("1000000.00"))
    usage_limit: int | None = Field(default=None, ge=1, le=1000000)
    valid_until: datetime | None = None
    show_at_checkout: bool = True
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def normalize_coupon_code(cls, v: str) -> str:
        cleaned = v.strip().upper().replace(" ", "")
        if not cleaned.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Coupon code must be alphanumeric (hyphens/underscores allowed).")
        return cleaned


class AdminCouponUpdateRequest(BaseModel):
    description: str | None = Field(default=None, max_length=255)
    discount_type: Literal["PERCENT", "FLAT_INR"] | None = None
    discount_value: Decimal | None = Field(default=None, gt=Decimal("0.00"), le=Decimal("100000.00"))
    max_discount_inr: Decimal | None = Field(default=None, gt=Decimal("0.00"), le=Decimal("100000.00"))
    min_order_inr: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("1000000.00"))
    usage_limit: int | None = Field(default=None, ge=1, le=1000000)
    valid_until: datetime | None = None
    show_at_checkout: bool | None = None
    is_active: bool | None = None


class AdminCouponSuspendRequest(BaseModel):
    suspend: bool
    reason: str | None = Field(default=None, max_length=300)


class AdminBillingSummaryResponse(BaseModel):
    total_revenue_inr: float
    monthly_revenue_inr: float
    total_refunded_inr: float
    total_gst_collected_inr: float
    paid_orders_count: int
    active_paid_subscriptions: int
    active_trials_count: int
    expired_trials_count: int
    pending_gst_verifications: int
    active_coupons_count: int