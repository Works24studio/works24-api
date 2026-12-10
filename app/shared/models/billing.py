import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class BillingPlan(Base):
    __tablename__ = "billing_plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    tagline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    price_monthly_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    price_annual_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    trial_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    job_post_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resume_unlock_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    validity_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    features_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_popular: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CompanyGstProfile(Base):
    __tablename__ = "company_gst_profiles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    has_gst: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True, index=True)
    legal_business_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address_line_1: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address_line_2: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(4), nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(12), nullable=True)

    # NOT_APPLICABLE | PENDING_ADMIN_REVIEW | VERIFIED | REJECTED
    gst_verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NOT_APPLICABLE", index=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PromoCoupon(Base):
    __tablename__ = "promo_coupons"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    discount_type: Mapped[str] = mapped_column(String(16), nullable=False, default="PERCENT")  # PERCENT | FLAT_INR
    discount_value: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    max_discount_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    min_order_inr: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    usage_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Checkout prompt & lifecycle governance
    show_at_checkout: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_suspended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PromoCouponRedemption(Base):
    __tablename__ = "promo_coupon_redemptions"
    __table_args__ = (
        UniqueConstraint("coupon_id", "user_id", name="uq_coupon_redemption_user"),
        UniqueConstraint("coupon_id", "company_id", name="uq_coupon_redemption_company"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    coupon_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("promo_coupons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("billing_payments.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    redeemed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CompanySubscription(Base):
    __tablename__ = "company_subscriptions"
    __table_args__ = (
        Index("ix_comp_subs_company_status", "company_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    initiated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("billing_plans.id", ondelete="RESTRICT"), nullable=False
    )
    billing_cycle: Mapped[str] = mapped_column(String(16), nullable=False, default="MONTHLY")  # TRIAL | MONTHLY | ANNUAL
    # TRIAL_ACTIVE | TRIAL_EXPIRED | ACTIVE | EXPIRED | CANCELLED
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE", index=True)

    is_trial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    trial_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    last_reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    plan: Mapped["BillingPlan"] = relationship()


class BillingPayment(Base):
    __tablename__ = "billing_payments"
    __table_args__ = (
        Index("ix_billing_payments_company_status", "company_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("company_subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("billing_plans.id", ondelete="RESTRICT"), nullable=False
    )
    coupon_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("promo_coupons.id", ondelete="SET NULL"), nullable=True
    )

    billing_cycle: Mapped[str] = mapped_column(String(16), nullable=False, default="MONTHLY")
    is_trial_payment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    cashfree_order_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    cashfree_payment_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    payment_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    base_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    taxable_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("18.00"))
    cgst_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    sgst_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    igst_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")

    # CREATED | PAID | FAILED | REFUND_INITIATED | REFUNDED
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="CREATED", index=True)
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    refund_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    refund_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    gateway_payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    plan: Mapped["BillingPlan"] = relationship()
    invoice: Mapped["BillingInvoice | None"] = relationship(back_populates="payment", uselist=False)


class BillingInvoice(Base):
    __tablename__ = "billing_invoices"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_number: Mapped[str] = mapped_column(String(36), unique=True, nullable=False, index=True)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("billing_payments.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    invoice_type: Mapped[str] = mapped_column(String(24), nullable=False)  # B2B_TAX_INVOICE | B2C_TAX_INVOICE
    itc_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ISSUED")  # ISSUED | VOIDED_REFUNDED

    seller_legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    seller_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    seller_address: Mapped[str] = mapped_column(Text, nullable=False)
    sac_code: Mapped[str] = mapped_column(String(16), nullable=False, default="998513")

    buyer_legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    buyer_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    buyer_address: Mapped[str] = mapped_column(Text, nullable=False)
    place_of_supply_state: Mapped[str] = mapped_column(String(120), nullable=False)
    place_of_supply_code: Mapped[str] = mapped_column(String(4), nullable=False)

    taxable_value_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    cgst_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    sgst_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    igst_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    payment: Mapped["BillingPayment"] = relationship(back_populates="invoice")


class CompanyCreditWallet(Base):
    __tablename__ = "company_credit_wallets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    job_credits_balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resume_credits_balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CompanyCreditLedger(Base):
    __tablename__ = "company_credit_ledgers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    credit_type: Mapped[str] = mapped_column(String(24), nullable=False)  # JOB_CREDIT | RESUME_CREDIT
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


DEFAULT_BILLING_PLANS: list[dict] = [
    {
        "code": "TRIAL_1",
        "name": "7-Day Full Platform Trial",
        "tagline": "Experience complete hiring & AI matching tools for 7 days at ₹1",
        "price_monthly_inr": Decimal("1.00"),
        "price_annual_inr": Decimal("1.00"),
        "trial_days": 7,
        "job_post_credits": 3,
        "resume_unlock_credits": 25,
        "validity_days": 7,
        "features_json": [
            "Full access to Works24 Employer & Agency workspace for 7 days",
            "Post up to 3 active job openings",
            "Unlock up to 25 verified candidate profiles & resumes",
            "AI Match candidate ranking & ATS interview pipeline",
        ],
        "is_popular": False,
        "is_active": True,
        "sort_order": 0,
    },
    {
        "code": "FREE",
        "name": "Free",
        "tagline": "Free forever • 1 job",
        "price_monthly_inr": Decimal("0.00"),
        "price_annual_inr": Decimal("0.00"),
        "trial_days": 0,
        "job_post_credits": 1,
        "resume_unlock_credits": 0,
        "validity_days": 30,
        "features_json": [
            "1 job posting per month",
            "3-day validity per job",
            "Up to 25 incoming applications",
            "Employer dashboard access",
            "Company profile",
            "Email notifications",
            "No long-term commitment",
        ],
        "is_popular": False,
        "is_active": True,
        "sort_order": 1,
    },
    {
        "code": "STARTER",
        "name": "Starter",
        "tagline": "₹99.80 effective cost per job",
        "price_monthly_inr": Decimal("499.00"),
        "price_annual_inr": Decimal("4488.00"),
        "trial_days": 0,
        "job_post_credits": 5,
        "resume_unlock_credits": 50,
        "validity_days": 30,
        "features_json": [
            "5 job postings per month",
            "7-day validity per job",
            "Unlimited incoming applications",
            "Employer dashboard access",
            "Company profile",
            "Email notifications",
            "No long-term commitment",
            "Basic AI candidate matching",
            "Candidate shortlisting",
            "Application management",
        ],
        "is_popular": False,
        "is_active": True,
        "sort_order": 2,
    },
    {
        "code": "GROWTH",
        "name": "Growth",
        "tagline": "₹86.60 effective cost per job",
        "price_monthly_inr": Decimal("1299.00"),
        "price_annual_inr": Decimal("11688.00"),
        "trial_days": 0,
        "job_post_credits": 15,
        "resume_unlock_credits": 150,
        "validity_days": 30,
        "features_json": [
            "15 job postings per month",
            "15-day validity per job",
            "Unlimited incoming applications",
            "Employer dashboard access",
            "Company profile",
            "Email notifications",
            "No long-term commitment",
            "Basic AI candidate matching",
            "Candidate shortlisting",
            "Application management",
            "Full 100-Point AI Match Score",
            "100 Direct WhatsApp & Call unlocks",
            "Priority search placement",
            "Instant candidate alerts",
        ],
        "is_popular": True,
        "is_active": True,
        "sort_order": 3,
    },
    {
        "code": "PRO",
        "name": "Pro",
        "tagline": "₹74.98 effective cost per job",
        "price_monthly_inr": Decimal("2999.00"),
        "price_annual_inr": Decimal("26988.00"),
        "trial_days": 0,
        "job_post_credits": 40,
        "resume_unlock_credits": 300,
        "validity_days": 30,
        "features_json": [
            "40 job postings per month",
            "30-day validity per job",
            "Unlimited incoming applications",
            "Employer dashboard access",
            "Company profile",
            "Email notifications",
            "No long-term commitment",
            "Basic AI candidate matching",
            "Candidate shortlisting",
            "Application management",
            "Full 100-Point AI Match Score",
            "100 Direct WhatsApp & Call unlocks",
            "Priority search placement",
            "Instant candidate alerts",
            "300 CV Database contact unlocks",
            "AI Auto-Invite top 50 candidates/job",
            "Verified Employer badge",
            "Up to 3 HR logins & CSV export",
        ],
        "is_popular": False,
        "is_active": True,
        "sort_order": 4,
    },
]

LEGACY_DEACTIVATED_PLAN_CODES: tuple[str, ...] = ("SCALE", "ENTERPRISE")


async def seed_default_billing_plans(db: AsyncSession) -> None:
    existing_plans = {
        p.code: p for p in (await db.execute(select(BillingPlan))).scalars().all()
    }
    changed = False

    for item in DEFAULT_BILLING_PLANS:
        existing = existing_plans.get(item["code"])
        if existing:
            if (
                existing.name != item["name"]
                or existing.tagline != item.get("tagline")
                or existing.price_monthly_inr != item["price_monthly_inr"]
                or existing.price_annual_inr != item["price_annual_inr"]
                or existing.trial_days != item["trial_days"]
                or existing.job_post_credits != item["job_post_credits"]
                or existing.resume_unlock_credits != item["resume_unlock_credits"]
                or existing.validity_days != item["validity_days"]
                or existing.features_json != item["features_json"]
                or existing.is_popular != item["is_popular"]
                or existing.is_active != item.get("is_active", True)
                or existing.sort_order != item["sort_order"]
            ):
                existing.name = item["name"]
                existing.tagline = item.get("tagline")
                existing.price_monthly_inr = item["price_monthly_inr"]
                existing.price_annual_inr = item["price_annual_inr"]
                existing.trial_days = item["trial_days"]
                existing.job_post_credits = item["job_post_credits"]
                existing.resume_unlock_credits = item["resume_unlock_credits"]
                existing.validity_days = item["validity_days"]
                existing.features_json = item["features_json"]
                existing.is_popular = item["is_popular"]
                existing.is_active = item.get("is_active", True)
                existing.sort_order = item["sort_order"]
                changed = True
        else:
            db.add(BillingPlan(**item))
            changed = True

    for old_code in LEGACY_DEACTIVATED_PLAN_CODES:
        old_plan = existing_plans.get(old_code)
        if old_plan and old_plan.is_active:
            old_plan.is_active = False
            changed = True

    if changed:
        await db.commit()