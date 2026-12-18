import base64
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete, cache_get_json, cache_set_json
from app.platform.modules.billing.cashfree_client import CashfreeClient
from app.platform.modules.billing.gst_service import (
    INDIAN_STATE_CODES,
    compute_gst_breakup,
    validate_gstin_format,
)
from app.platform.modules.billing.invoice_pdf import build_tax_invoice_pdf
from app.platform.modules.billing.schemas import (
    BillingStatusResponse,
    CheckoutQuoteRequest,
    CreateCheckoutOrderRequest,
)
from app.platform.modules.notifications.service import NotificationService
from app.shared.models.billing import (
    BillingInvoice,
    BillingPayment,
    BillingPlan,
    CompanyCreditLedger,
    CompanyCreditWallet,
    CompanyGstProfile,
    CompanySubscription,
    PromoCoupon,
    PromoCouponRedemption,
    seed_default_billing_plans,
)
from app.shared.models.company import Company
from app.shared.models.user import User


def _resolve_state_code_from_name(state_name: str) -> str:
    target = state_name.strip().lower()
    for code, name in INDIAN_STATE_CODES.items():
        if name.lower() == target:
            return code
    return settings.WORKS24_REGISTERED_STATE_CODE


def _compute_coupon_discount(coupon: PromoCoupon, base_amount: Decimal) -> Decimal:
    if coupon.discount_type == "FLAT_INR":
        return min(base_amount, coupon.discount_value).quantize(Decimal("0.01"))
    discount = (base_amount * (coupon.discount_value / Decimal("100"))).quantize(Decimal("0.01"))
    if coupon.max_discount_inr is not None:
        discount = min(discount, coupon.max_discount_inr)
    return min(base_amount, discount).quantize(Decimal("0.01"))


def _build_cashfree_notify_url() -> str:
    portal_url = (settings.EMPLOYER_PORTAL_URL or "").rstrip("/")
    if "works24-frontend.vercel.app" in portal_url:
        api_root = portal_url.replace("works24-frontend.vercel.app", "works24-api.onrender.com")
    else:
        api_root = portal_url
    return f"{api_root}{settings.API_V1_PREFIX}/webhooks/cashfree"


class PlatformBillingService:
    @staticmethod
    async def assert_company_entitlement_active(
        db: AsyncSession,
        company_id: UUID,
    ) -> BillingStatusResponse:
        """
        Server-side entitlement gate. Raises HTTP 402 PAYMENT_REQUIRED if the workspace
        has an expired trial/plan or has not activated any plan yet.
        """
        status = await PlatformBillingService.get_company_billing_status(
            db=db, company_id=company_id
        )
        if status.is_locked:
            raise Works24Exception(
                message=status.lock_message
                or "Your Works24 trial or subscription has ended. Please choose a plan to continue.",
                status_code=402,
                code="TRIAL_EXPIRED_PAYMENT_REQUIRED",
            )
        if status.entitlement_state == "NO_PLAN":
            raise Works24Exception(
                message="Please activate a plan or start your 7-day ₹1 trial before using this hiring feature.",
                status_code=402,
                code="PLAN_REQUIRED",
            )
        return status

    @staticmethod
    async def consume_company_credit(
        db: AsyncSession,
        company_id: UUID,
        actor_user_id: UUID,
        credit_type: Literal["JOB_CREDIT", "RESUME_CREDIT"],
        amount: int,
        reason: str,
        reference_id: str,
    ) -> dict:
        """
        Atomically verifies active entitlement, checks idempotency by reference_id,
        locks the company wallet (FOR UPDATE), deducts credits, and writes a ledger entry.
        Caller owns db.commit() and should clear billing:entitlement:{company_id} after commit.
        """
        if amount <= 0:
            raise ValueError("Credit consumption amount must be positive.")

        await PlatformBillingService.assert_company_entitlement_active(
            db=db, company_id=company_id
        )

        # Idempotency guard: never charge the same reference_id twice
        already_charged = (
            await db.execute(
                select(CompanyCreditLedger.id)
                .where(
                    CompanyCreditLedger.company_id == company_id,
                    CompanyCreditLedger.credit_type == credit_type,
                    CompanyCreditLedger.reference_id == reference_id,
                    CompanyCreditLedger.delta < 0,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if already_charged:
            return {"deducted": False, "already_charged": True}

        wallet = (
            await db.execute(
                select(CompanyCreditWallet)
                .where(CompanyCreditWallet.company_id == company_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not wallet:
            wallet = CompanyCreditWallet(
                company_id=company_id,
                job_credits_balance=0,
                resume_credits_balance=0,
            )
            db.add(wallet)
            await db.flush()

        if credit_type == "JOB_CREDIT":
            if wallet.job_credits_balance < amount:
                raise Works24Exception(
                    message="You have 0 job posting credits remaining. Upgrade your plan to publish more jobs.",
                    status_code=402,
                    code="INSUFFICIENT_JOB_CREDITS",
                )
            wallet.job_credits_balance -= amount
            balance_after = wallet.job_credits_balance
        else:
            if wallet.resume_credits_balance < amount:
                raise Works24Exception(
                    message="You have 0 resume unlock credits remaining. Upgrade your plan to unlock more candidate contacts.",
                    status_code=402,
                    code="INSUFFICIENT_RESUME_CREDITS",
                )
            wallet.resume_credits_balance -= amount
            balance_after = wallet.resume_credits_balance

        db.add(
            CompanyCreditLedger(
                company_id=company_id,
                actor_user_id=actor_user_id,
                credit_type=credit_type,
                delta=-amount,
                balance_after=balance_after,
                reason=reason[:255],
                reference_id=reference_id[:64],
            )
        )
        return {
            "deducted": True,
            "already_charged": False,
            "balance_after": balance_after,
        }

    @staticmethod
    async def activate_free_plan(
        db: AsyncSession,
        user: User,
        company_id: UUID,
    ) -> dict:
        """
        Server-side activation for the ₹0 FREE plan without touching Cashfree PG.
        Enforces 1-time free tier activation per company and blocks downgrade if
        an active paid or trial subscription is already running.
        """
        await seed_default_billing_plans(db)
        free_plan = (
            await db.execute(
                select(BillingPlan).where(
                    BillingPlan.code == "FREE",
                    BillingPlan.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if not free_plan:
            raise ResourceNotFoundError("The Free plan is currently unavailable.")

        now = datetime.now(timezone.utc)

        active_sub = (
            await db.execute(
                select(CompanySubscription)
                .options(selectinload(CompanySubscription.plan))
                .where(
                    CompanySubscription.company_id == company_id,
                    CompanySubscription.status.in_(["ACTIVE", "TRIAL_ACTIVE"]),
                    CompanySubscription.current_period_end > now,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if active_sub:
            raise Works24Exception(
                message=f"Your workspace already has an active plan ({active_sub.plan.name if active_sub.plan else active_sub.status}).",
                status_code=400,
                code="ACTIVE_PLAN_EXISTS",
            )

        prior_free = (
            await db.execute(
                select(CompanySubscription.id)
                .where(
                    CompanySubscription.company_id == company_id,
                    CompanySubscription.plan_id == free_plan.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if prior_free:
            raise Works24Exception(
                message="Your organisation has already activated the Free starter tier. Please upgrade to a paid plan to continue.",
                status_code=400,
                code="FREE_PLAN_ALREADY_USED",
            )

        end_dt = now + timedelta(days=free_plan.validity_days or 30)
        sub = CompanySubscription(
            company_id=company_id,
            initiated_by_user_id=user.id,
            plan_id=free_plan.id,
            billing_cycle="MONTHLY",
            status="ACTIVE",
            is_trial=False,
            current_period_start=now,
            current_period_end=end_dt,
        )
        db.add(sub)
        await db.flush()

        wallet = (
            await db.execute(
                select(CompanyCreditWallet)
                .where(CompanyCreditWallet.company_id == company_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not wallet:
            wallet = CompanyCreditWallet(
                company_id=company_id,
                job_credits_balance=0,
                resume_credits_balance=0,
            )
            db.add(wallet)
            await db.flush()

        if free_plan.job_post_credits > 0:
            wallet.job_credits_balance += free_plan.job_post_credits
            db.add(
                CompanyCreditLedger(
                    company_id=company_id,
                    actor_user_id=user.id,
                    credit_type="JOB_CREDIT",
                    delta=free_plan.job_post_credits,
                    balance_after=wallet.job_credits_balance,
                    reason="Plan Activated: Free",
                    reference_id="FREE_PLAN",
                )
            )

        if free_plan.resume_unlock_credits > 0:
            wallet.resume_credits_balance += free_plan.resume_unlock_credits
            db.add(
                CompanyCreditLedger(
                    company_id=company_id,
                    actor_user_id=user.id,
                    credit_type="RESUME_CREDIT",
                    delta=free_plan.resume_unlock_credits,
                    balance_after=wallet.resume_credits_balance,
                    reason="Plan Activated: Free",
                    reference_id="FREE_PLAN",
                )
            )

        await NotificationService.emit(
            db,
            user_id=user.id,
            company_id=company_id,
            category="BILLING",
            severity="SUCCESS",
            title="Free Plan Activated",
            message=f"Your Free plan is active with {free_plan.job_post_credits} job posting credit.",
            action_url="/employer/billing",
        )

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="BILLING_FREE_PLAN_ACTIVATED",
            resource_type="COMPANY_SUBSCRIPTION",
            resource_id=sub.id,
        )
        await db.commit()
        await cache_delete(f"billing:entitlement:{company_id}")

        return {
            "activated": True,
            "plan_code": free_plan.code,
            "plan_name": free_plan.name,
            "current_period_end": end_dt,
            "job_credits_balance": wallet.job_credits_balance,
            "resume_credits_balance": wallet.resume_credits_balance,
            "message": f"Free plan activated with {free_plan.job_post_credits} job posting credit.",
        }

    @staticmethod
    async def list_plans(db: AsyncSession, company_id: UUID | None = None) -> dict:
        await seed_default_billing_plans(db)
        plans = (
            await db.execute(
                select(BillingPlan)
                .where(BillingPlan.is_active.is_(True))
                .order_by(BillingPlan.sort_order.asc())
            )
        ).scalars().all()

        eligible_for_trial = True
        if company_id:
            prior_trial = (
                await db.execute(
                    select(CompanySubscription.id)
                    .where(
                        CompanySubscription.company_id == company_id,
                        CompanySubscription.is_trial.is_(True),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            eligible_for_trial = prior_trial is None

        trial_plan = next((p for p in plans if p.code == "TRIAL_1"), None)
        paid_plans = [p for p in plans if p.code != "TRIAL_1"]

        return {
            "eligible_for_trial": bool(eligible_for_trial and trial_plan is not None),
            "trial_plan": trial_plan,
            "plans": paid_plans,
            "gst_rate": 18,
            "seller_legal_name": settings.WORKS24_LEGAL_NAME,
        }

    @staticmethod
    async def list_available_coupons_for_checkout(
        db: AsyncSession,
        company_id: UUID,
        user_id: UUID,
        plan_code: str | None = None,
        billing_cycle: str = "MONTHLY",
    ) -> dict:
        cycle = (billing_cycle or "MONTHLY").upper()
        if cycle == "TRIAL" or (plan_code and plan_code.upper() in ("TRIAL_1", "FREE")):
            return {"items": [], "best_coupon_code": None}

        base_amount: Decimal | None = None
        if plan_code:
            plan = (
                await db.execute(
                    select(BillingPlan).where(
                        BillingPlan.code == plan_code.upper(),
                        BillingPlan.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if plan:
                base_amount = plan.price_annual_inr if cycle == "ANNUAL" else plan.price_monthly_inr

        now = datetime.now(timezone.utc)
        coupons = (
            await db.execute(
                select(PromoCoupon)
                .where(
                    PromoCoupon.is_active.is_(True),
                    PromoCoupon.is_suspended.is_(False),
                    PromoCoupon.is_deleted.is_(False),
                    PromoCoupon.show_at_checkout.is_(True),
                    or_(PromoCoupon.valid_until.is_(None), PromoCoupon.valid_until > now),
                )
                .order_by(PromoCoupon.created_at.desc())
            )
        ).scalars().all()

        if not coupons:
            return {"items": [], "best_coupon_code": None}

        redeemed_ids = set(
            (
                await db.execute(
                    select(PromoCouponRedemption.coupon_id).where(
                        or_(
                            PromoCouponRedemption.user_id == user_id,
                            PromoCouponRedemption.company_id == company_id,
                        )
                    )
                )
            ).scalars().all()
        )

        eligible_items: list[dict] = []
        for c in coupons:
            if c.id in redeemed_ids:
                continue
            if c.usage_limit is not None and c.used_count >= c.usage_limit:
                continue

            meets_min = True
            estimated_savings = 0.0
            if base_amount is not None:
                meets_min = base_amount >= c.min_order_inr
                if meets_min:
                    estimated_savings = float(_compute_coupon_discount(c, base_amount))

            eligible_items.append(
                {
                    "code": c.code,
                    "description": c.description
                    or (
                        f"Save {int(c.discount_value)}% on your plan"
                        if c.discount_type == "PERCENT"
                        else f"Flat ₹{float(c.discount_value):,.0f} OFF on your plan"
                    ),
                    "discount_type": c.discount_type,
                    "discount_value": float(c.discount_value),
                    "max_discount_inr": float(c.max_discount_inr) if c.max_discount_inr is not None else None,
                    "min_order_inr": float(c.min_order_inr),
                    "valid_until": c.valid_until,
                    "meets_min_order": meets_min,
                    "estimated_savings_inr": estimated_savings,
                }
            )

        eligible_items.sort(
            key=lambda x: (x["meets_min_order"], x["estimated_savings_inr"]),
            reverse=True,
        )
        best = next((item["code"] for item in eligible_items if item["meets_min_order"]), None)
        return {"items": eligible_items, "best_coupon_code": best}

    @staticmethod
    async def calculate_quote(
        db: AsyncSession,
        company_id: UUID,
        user_id: UUID,
        payload: CheckoutQuoteRequest,
    ) -> dict:
        await seed_default_billing_plans(db)
        plan = (
            await db.execute(select(BillingPlan).where(BillingPlan.code == payload.plan_code.upper()))
        ).scalar_one_or_none()
        if not plan or not plan.is_active:
            raise ResourceNotFoundError("Selected billing plan was not found.")

        if plan.code == "TRIAL_1" or payload.billing_cycle == "TRIAL":
            prior_trial = (
                await db.execute(
                    select(CompanySubscription.id).where(
                        CompanySubscription.company_id == company_id,
                        CompanySubscription.is_trial.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if prior_trial:
                raise Works24Exception(
                    message="Your organisation has already used the 7-day ₹1 trial. Please select one of our full plans.",
                    status_code=400,
                    code="TRIAL_ALREADY_USED",
                )
            if payload.coupon_code and payload.coupon_code.strip():
                raise Works24Exception(
                    message="Promo coupons cannot be applied to the ₹1 7-day trial.",
                    status_code=400,
                    code="COUPON_NOT_ALLOWED_ON_TRIAL",
                )
            base_amount = plan.price_monthly_inr
            cycle = "TRIAL"
        else:
            cycle = payload.billing_cycle
            base_amount = plan.price_annual_inr if cycle == "ANNUAL" else plan.price_monthly_inr

        discount = Decimal("0.00")
        coupon_obj: PromoCoupon | None = None
        if payload.coupon_code and payload.coupon_code.strip() and cycle != "TRIAL" and base_amount > Decimal("0.00"):
            code_clean = payload.coupon_code.strip().upper()
            coupon_obj = (
                await db.execute(
                    select(PromoCoupon).where(
                        PromoCoupon.code == code_clean,
                        PromoCoupon.is_deleted.is_(False),
                    )
                )
            ).scalar_one_or_none()

            if not coupon_obj or not coupon_obj.is_active:
                raise Works24Exception(
                    message="Invalid or inactive promo coupon code.",
                    status_code=400,
                    code="INVALID_COUPON",
                )
            if coupon_obj.is_suspended:
                raise Works24Exception(
                    message="This promo coupon is currently suspended and cannot be used.",
                    status_code=400,
                    code="COUPON_SUSPENDED",
                )
            if coupon_obj.valid_until and coupon_obj.valid_until < datetime.now(timezone.utc):
                raise Works24Exception(
                    message="This promo coupon has expired.",
                    status_code=400,
                    code="COUPON_EXPIRED",
                )
            if coupon_obj.usage_limit is not None and coupon_obj.used_count >= coupon_obj.usage_limit:
                raise Works24Exception(
                    message="This promo coupon has reached its global redemption limit.",
                    status_code=400,
                    code="COUPON_LIMIT_REACHED",
                )
            if base_amount < coupon_obj.min_order_inr:
                raise Works24Exception(
                    message=f"Minimum order amount of ₹{coupon_obj.min_order_inr:,.2f} is required for this coupon.",
                    status_code=400,
                    code="COUPON_MIN_ORDER",
                )

            already_used = (
                await db.execute(
                    select(PromoCouponRedemption.id)
                    .where(
                        PromoCouponRedemption.coupon_id == coupon_obj.id,
                        or_(
                            PromoCouponRedemption.user_id == user_id,
                            PromoCouponRedemption.company_id == company_id,
                        ),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if already_used:
                raise Works24Exception(
                    message="You have already redeemed this promo coupon. Each coupon is limited to one-time use.",
                    status_code=400,
                    code="COUPON_ALREADY_USED",
                )

            discount = _compute_coupon_discount(coupon_obj, base_amount)

        taxable = max(Decimal("0.00"), base_amount - discount)
        gst_split = compute_gst_breakup(taxable, payload.buyer_state_code)

        return {
            "plan_id": str(plan.id),
            "plan_code": plan.code,
            "plan_name": plan.name,
            "billing_cycle": cycle,
            "coupon_id": str(coupon_obj.id) if coupon_obj else None,
            "coupon_code": coupon_obj.code if coupon_obj else None,
            "base_amount_inr": float(base_amount),
            "discount_amount_inr": float(discount),
            "taxable_amount_inr": float(gst_split["taxable_amount_inr"]),
            "gst_rate": 18.0,
            "is_intra_state": gst_split["is_intra_state"],
            "cgst_amount_inr": float(gst_split["cgst_amount_inr"]),
            "sgst_amount_inr": float(gst_split["sgst_amount_inr"]),
            "igst_amount_inr": float(gst_split["igst_amount_inr"]),
            "total_amount_inr": float(gst_split["total_amount_inr"]),
            "invoice_type": "B2B_TAX_INVOICE" if payload.has_gst else "B2C_TAX_INVOICE",
            "itc_eligible": bool(payload.has_gst),
        }

    @staticmethod
    async def create_checkout_order(
        db: AsyncSession,
        user: User,
        company_id: UUID,
        payload: CreateCheckoutOrderRequest,
    ) -> dict:
        if payload.plan_code.strip().upper() == "FREE":
            raise Works24Exception(
                message="The Free plan does not require Cashfree checkout. Use direct free-plan activation instead.",
                status_code=400,
                code="FREE_PLAN_USE_DIRECT_ACTIVATE",
            )

        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("Company workspace not found.")

        gst_in = payload.gst_details
        normalized_gstin: str | None = None
        state_code = (gst_in.state_code or "").strip() or _resolve_state_code_from_name(gst_in.state)

        if gst_in.has_gst:
            is_valid, normalized_gstin, err_msg = validate_gstin_format(gst_in.gstin or "")
            if not is_valid:
                raise Works24Exception(message=err_msg, status_code=400, code="INVALID_GSTIN")
            state_code = normalized_gstin[:2]

        gst_profile = (
            await db.execute(select(CompanyGstProfile).where(CompanyGstProfile.company_id == company_id))
        ).scalar_one_or_none()
        if not gst_profile:
            gst_profile = CompanyGstProfile(company_id=company_id)
            db.add(gst_profile)

        gst_profile.has_gst = gst_in.has_gst
        gst_profile.gstin = normalized_gstin if gst_in.has_gst else None
        gst_profile.legal_business_name = (gst_in.legal_business_name or company.name).strip()
        gst_profile.address_line_1 = gst_in.address_line_1.strip()
        gst_profile.address_line_2 = gst_in.address_line_2.strip() if gst_in.address_line_2 else None
        gst_profile.city = gst_in.city.strip()
        gst_profile.state = INDIAN_STATE_CODES.get(state_code, gst_in.state.strip())
        gst_profile.state_code = state_code
        gst_profile.pincode = gst_in.pincode.strip()
        gst_profile.gst_verification_status = (
            "PENDING_ADMIN_REVIEW" if gst_in.has_gst else "NOT_APPLICABLE"
        )
        gst_profile.rejection_reason = None

        quote = await PlatformBillingService.calculate_quote(
            db=db,
            company_id=company_id,
            user_id=user.id,
            payload=CheckoutQuoteRequest(
                plan_code=payload.plan_code,
                billing_cycle=payload.billing_cycle,
                coupon_code=payload.coupon_code,
                buyer_state_code=state_code,
                has_gst=gst_in.has_gst,
            ),
        )

        if Decimal(str(quote["total_amount_inr"])) <= Decimal("0.00"):
            raise Works24Exception(
                message="Zero-value orders cannot be processed through Cashfree. Please activate the Free plan directly.",
                status_code=400,
                code="FREE_PLAN_USE_DIRECT_ACTIVATE",
            )

        year = datetime.now(timezone.utc).year
        rand_hex = secrets.token_hex(4).upper()
        payment_code = f"PAY-{year}-{rand_hex[:6]}"
        cashfree_order_id = f"W24_{year}_{secrets.token_hex(6).upper()}"

        payment = BillingPayment(
            payment_code=payment_code,
            company_id=company_id,
            user_id=user.id,
            plan_id=UUID(quote["plan_id"]),
            coupon_id=UUID(quote["coupon_id"]) if quote["coupon_id"] else None,
            billing_cycle=quote["billing_cycle"],
            is_trial_payment=(quote["billing_cycle"] == "TRIAL"),
            cashfree_order_id=cashfree_order_id,
            base_amount_inr=Decimal(str(quote["base_amount_inr"])),
            discount_amount_inr=Decimal(str(quote["discount_amount_inr"])),
            taxable_amount_inr=Decimal(str(quote["taxable_amount_inr"])),
            cgst_amount_inr=Decimal(str(quote["cgst_amount_inr"])),
            sgst_amount_inr=Decimal(str(quote["sgst_amount_inr"])),
            igst_amount_inr=Decimal(str(quote["igst_amount_inr"])),
            total_amount_inr=Decimal(str(quote["total_amount_inr"])),
            status="CREATED",
        )
        db.add(payment)
        await db.flush()

        return_url = f"{settings.EMPLOYER_PORTAL_URL}/employer/billing/callback?order_id={cashfree_order_id}"
        notify_url = _build_cashfree_notify_url()

        cf_order = await CashfreeClient.create_order(
            order_id=cashfree_order_id,
            order_amount=payment.total_amount_inr,
            customer_id=str(user.id),
            customer_name=company.representative_name or company.name,
            customer_email=company.work_email or user.email,
            customer_phone=company.mobile_number or user.phone or "9999999999",
            return_url=return_url,
            notify_url=notify_url,
            order_note=f"Works24 (VAM) - {quote['plan_name']} ({quote['billing_cycle']})",
        )

        payment.payment_session_id = cf_order.get("payment_session_id")
        payment.gateway_payload_json = cf_order

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action=f"BILLING_ORDER_CREATED:{payment.payment_code}",
            resource_type="BILLING_PAYMENT",
            resource_id=payment.id,
        )
        await db.commit()

        return {
            "payment_id": str(payment.id),
            "payment_code": payment.payment_code,
            "cashfree_order_id": cashfree_order_id,
            "payment_session_id": payment.payment_session_id,
            "cashfree_env": settings.CASHFREE_ENV.upper(),
            "quote": quote,
        }

    @staticmethod
    async def finalize_paid_order(
        db: AsyncSession,
        cashfree_order_id: str,
        cashfree_payment_id: str | None = None,
        gateway_payload: dict | None = None,
    ) -> BillingPayment:
        payment = (
            await db.execute(
                select(BillingPayment)
                .options(selectinload(BillingPayment.plan), selectinload(BillingPayment.invoice))
                .where(BillingPayment.cashfree_order_id == cashfree_order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()

        if not payment:
            raise ResourceNotFoundError(f"Billing order {cashfree_order_id} not found.")

        if payment.status == "PAID":
            return payment

        now = datetime.now(timezone.utc)
        payment.status = "PAID"
        payment.cashfree_payment_id = cashfree_payment_id or payment.cashfree_payment_id
        payment.paid_at = now
        if gateway_payload:
            payment.gateway_payload_json = gateway_payload

        if payment.coupon_id:
            coupon = (
                await db.execute(
                    select(PromoCoupon)
                    .where(PromoCoupon.id == payment.coupon_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if coupon:
                existing_redemption = (
                    await db.execute(
                        select(PromoCouponRedemption.id).where(
                            PromoCouponRedemption.coupon_id == coupon.id,
                            or_(
                                PromoCouponRedemption.user_id == payment.user_id,
                                PromoCouponRedemption.company_id == payment.company_id,
                            ),
                        )
                    )
                ).scalar_one_or_none()
                if not existing_redemption and payment.user_id:
                    db.add(
                        PromoCouponRedemption(
                            coupon_id=coupon.id,
                            user_id=payment.user_id,
                            company_id=payment.company_id,
                            payment_id=payment.id,
                        )
                    )
                    coupon.used_count += 1

        prior_subs = (
            await db.execute(
                select(CompanySubscription).where(
                    CompanySubscription.company_id == payment.company_id,
                    CompanySubscription.status.in_(["ACTIVE", "TRIAL_ACTIVE", "TRIAL_EXPIRED"]),
                )
            )
        ).scalars().all()
        for old_sub in prior_subs:
            old_sub.status = "EXPIRED"

        plan = payment.plan
        if payment.is_trial_payment or plan.trial_days > 0:
            days = plan.trial_days or 7
            end_dt = now + timedelta(days=days)
            sub = CompanySubscription(
                company_id=payment.company_id,
                initiated_by_user_id=payment.user_id,
                plan_id=plan.id,
                billing_cycle="TRIAL",
                status="TRIAL_ACTIVE",
                is_trial=True,
                trial_started_at=now,
                trial_ends_at=end_dt,
                current_period_start=now,
                current_period_end=end_dt,
            )
        else:
            days = 365 if payment.billing_cycle == "ANNUAL" else (plan.validity_days or 30)
            end_dt = now + timedelta(days=days)
            sub = CompanySubscription(
                company_id=payment.company_id,
                initiated_by_user_id=payment.user_id,
                plan_id=plan.id,
                billing_cycle=payment.billing_cycle,
                status="ACTIVE",
                is_trial=False,
                current_period_start=now,
                current_period_end=end_dt,
            )
        db.add(sub)
        await db.flush()
        payment.subscription_id = sub.id

        wallet = (
            await db.execute(
                select(CompanyCreditWallet)
                .where(CompanyCreditWallet.company_id == payment.company_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not wallet:
            wallet = CompanyCreditWallet(company_id=payment.company_id)
            db.add(wallet)
            await db.flush()

        wallet.job_credits_balance += plan.job_post_credits
        wallet.resume_credits_balance += plan.resume_unlock_credits

        db.add(
            CompanyCreditLedger(
                company_id=payment.company_id,
                actor_user_id=payment.user_id,
                credit_type="JOB_CREDIT",
                delta=plan.job_post_credits,
                balance_after=wallet.job_credits_balance,
                reason=f"Plan Activated: {plan.name}",
                reference_id=payment.payment_code,
            )
        )
        db.add(
            CompanyCreditLedger(
                company_id=payment.company_id,
                actor_user_id=payment.user_id,
                credit_type="RESUME_CREDIT",
                delta=plan.resume_unlock_credits,
                balance_after=wallet.resume_credits_balance,
                reason=f"Plan Activated: {plan.name}",
                reference_id=payment.payment_code,
            )
        )

        company = (await db.execute(select(Company).where(Company.id == payment.company_id))).scalar_one()
        gst_prof = (
            await db.execute(select(CompanyGstProfile).where(CompanyGstProfile.company_id == payment.company_id))
        ).scalar_one_or_none()

        inv_count = (await db.execute(select(func.count(BillingInvoice.id)))).scalar_one()
        inv_num = f"W24-INV-{now.year}-{inv_count + 1:05d}"

        has_gst = bool(gst_prof and gst_prof.has_gst and gst_prof.gstin)
        buyer_addr = (
            ", ".join(
                p
                for p in [
                    gst_prof.address_line_1 if gst_prof else None,
                    gst_prof.address_line_2 if gst_prof else None,
                    gst_prof.city if gst_prof else company.city,
                    gst_prof.state if gst_prof else None,
                    gst_prof.pincode if gst_prof else None,
                ]
                if p
            )
            or company.city
            or "India"
        )

        invoice = BillingInvoice(
            invoice_number=inv_num,
            payment_id=payment.id,
            company_id=payment.company_id,
            user_id=payment.user_id,
            invoice_type="B2B_TAX_INVOICE" if has_gst else "B2C_TAX_INVOICE",
            itc_eligible=has_gst,
            seller_legal_name=settings.WORKS24_LEGAL_NAME,
            seller_gstin=settings.WORKS24_GSTIN,
            seller_address=settings.WORKS24_REGISTERED_ADDRESS,
            sac_code=settings.WORKS24_SAC_CODE,
            buyer_legal_name=(gst_prof.legal_business_name if gst_prof and gst_prof.legal_business_name else company.name),
            buyer_gstin=gst_prof.gstin if has_gst else None,
            buyer_address=buyer_addr,
            place_of_supply_state=(gst_prof.state if gst_prof and gst_prof.state else settings.WORKS24_REGISTERED_STATE),
            place_of_supply_code=(gst_prof.state_code if gst_prof and gst_prof.state_code else settings.WORKS24_REGISTERED_STATE_CODE),
            taxable_value_inr=payment.taxable_amount_inr,
            cgst_inr=payment.cgst_amount_inr,
            sgst_inr=payment.sgst_amount_inr,
            igst_inr=payment.igst_amount_inr,
            total_inr=payment.total_amount_inr,
        )
        db.add(invoice)

        if payment.user_id:
            await NotificationService.emit(
                db,
                user_id=payment.user_id,
                company_id=payment.company_id,
                category="BILLING",
                severity="SUCCESS",
                title=f"Plan Activated: {plan.name}",
                message=f"Payment {payment.payment_code} confirmed. Tax Invoice {inv_num} is ready in Billing.",
                action_url="/employer/billing",
            )

        await log_audit_event(
            db=db,
            actor_user_id=payment.user_id,
            action=f"BILLING_PAYMENT_PAID:{payment.payment_code}:{inv_num}",
            resource_type="BILLING_PAYMENT",
            resource_id=payment.id,
        )
        await db.commit()
        await db.refresh(invoice)

        await cache_delete(f"billing:entitlement:{payment.company_id}")

        try:
            pdf_bytes = build_tax_invoice_pdf(invoice, payment, plan.name)
            payer_user = (
                await db.execute(select(User).where(User.id == payment.user_id))
            ).scalar_one_or_none() if payment.user_id else None
            recipient = company.work_email or (payer_user.email if payer_user else None)
            if recipient:
                await send_email(
                    to_email=recipient,
                    subject=f"Works24 (VAM) Tax Invoice {inv_num} — Payment Confirmed ({payment.payment_code})",
                    html_body=(
                        f"<p>Hello {company.representative_name or company.name},</p>"
                        f"<p>Thank you for your payment of <strong>₹{payment.total_amount_inr:,.2f}</strong> "
                        f"for <strong>{plan.name}</strong> on Works24 (operated by {settings.WORKS24_LEGAL_NAME}).</p>"
                        f"<p><strong>Payment ID:</strong> {payment.payment_code}<br/>"
                        f"<strong>Invoice Number:</strong> {inv_num} ({'B2B ITC Eligible' if has_gst else 'B2C'})</p>"
                        "<p>Your official GST Tax Invoice PDF is attached to this email and available in your Billing History.</p>"
                    ),
                    attachments=[
                        {
                            "filename": f"{inv_num}.pdf",
                            "content": base64.b64encode(pdf_bytes).decode("utf-8"),
                        }
                    ],
                )
        except Exception:
            pass

        return payment

    @staticmethod
    async def verify_order_status(db: AsyncSession, company_id: UUID, order_id: str) -> dict:
        payment = (
            await db.execute(
                select(BillingPayment)
                .options(selectinload(BillingPayment.plan), selectinload(BillingPayment.invoice))
                .where(
                    BillingPayment.company_id == company_id,
                    BillingPayment.cashfree_order_id == order_id,
                )
            )
        ).scalar_one_or_none()
        if not payment:
            raise ResourceNotFoundError("Order not found for your workspace.")

        if payment.status == "PAID":
            return {
                "status": "PAID",
                "payment_code": payment.payment_code,
                "invoice_number": payment.invoice.invoice_number if payment.invoice else None,
                "invoice_id": str(payment.invoice.id) if payment.invoice else None,
            }

        cf_order, cf_payments = await CashfreeClient.fetch_order_payments(order_id)
        order_status = str(cf_order.get("order_status") or "").upper()
        success_txn = next(
            (p for p in cf_payments if str(p.get("payment_status") or "").upper() == "SUCCESS"),
            None,
        )

        if order_status == "PAID" or success_txn:
            cf_pay_id = str(success_txn.get("cf_payment_id")) if success_txn else None
            settled = await PlatformBillingService.finalize_paid_order(
                db=db,
                cashfree_order_id=order_id,
                cashfree_payment_id=cf_pay_id,
                gateway_payload={"order": cf_order, "payments": cf_payments},
            )
            inv = (
                await db.execute(select(BillingInvoice).where(BillingInvoice.payment_id == settled.id))
            ).scalar_one_or_none()
            return {
                "status": "PAID",
                "payment_code": settled.payment_code,
                "invoice_number": inv.invoice_number if inv else None,
                "invoice_id": str(inv.id) if inv else None,
            }

        return {
            "status": payment.status,
            "gateway_order_status": order_status or "PENDING",
            "payment_code": payment.payment_code,
        }

    @staticmethod
    async def get_company_billing_status(db: AsyncSession, company_id: UUID) -> BillingStatusResponse:
        cache_key = f"billing:entitlement:{company_id}"
        cached = await cache_get_json(cache_key)
        if cached:
            return BillingStatusResponse.model_validate(cached)

        now = datetime.now(timezone.utc)
        sub = (
            await db.execute(
                select(CompanySubscription)
                .options(selectinload(CompanySubscription.plan))
                .where(CompanySubscription.company_id == company_id)
                .order_by(CompanySubscription.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        prior_trial = (
            await db.execute(
                select(CompanySubscription.id)
                .where(
                    CompanySubscription.company_id == company_id,
                    CompanySubscription.is_trial.is_(True),
                )
                .limit(1)
            )
        ).scalar_one_or_none()

        wallet = (
            await db.execute(select(CompanyCreditWallet).where(CompanyCreditWallet.company_id == company_id))
        ).scalar_one_or_none()

        gst_prof = (
            await db.execute(select(CompanyGstProfile).where(CompanyGstProfile.company_id == company_id))
        ).scalar_one_or_none()

        entitlement_state = "NO_PLAN"
        is_locked = False
        lock_message = None

        if sub:
            if sub.is_trial:
                if sub.trial_ends_at and sub.trial_ends_at <= now:
                    if sub.status != "TRIAL_EXPIRED":
                        sub.status = "TRIAL_EXPIRED"
                        await db.commit()
                    entitlement_state = "TRIAL_EXPIRED"
                    is_locked = True
                    lock_message = (
                        "Sorry, your 7-day ₹1 trial has expired. Complete payment or choose a plan to continue using Works24 services."
                    )
                else:
                    entitlement_state = "TRIAL_ACTIVE"
            else:
                if sub.current_period_end <= now:
                    if sub.status != "EXPIRED":
                        sub.status = "EXPIRED"
                        await db.commit()
                    entitlement_state = "TRIAL_EXPIRED"
                    is_locked = True
                    lock_message = (
                        "Sorry, your Works24 subscription period has ended. Complete payment or choose a plan to continue using Works24 services."
                    )
                elif sub.status == "ACTIVE":
                    entitlement_state = "ACTIVE"

        result = BillingStatusResponse(
            company_id=company_id,
            entitlement_state=entitlement_state,  # type: ignore[arg-type]
            is_locked=is_locked,
            lock_message=lock_message,
            eligible_for_trial=(prior_trial is None),
            plan_code=sub.plan.code if sub and sub.plan else None,
            plan_name=sub.plan.name if sub and sub.plan else None,
            is_trial=sub.is_trial if sub else False,
            trial_ends_at=sub.trial_ends_at if sub else None,
            current_period_end=sub.current_period_end if sub else None,
            job_credits_balance=wallet.job_credits_balance if wallet else 0,
            resume_credits_balance=wallet.resume_credits_balance if wallet else 0,
            gst_profile={
                "has_gst": gst_prof.has_gst,
                "gstin": gst_prof.gstin,
                "legal_business_name": gst_prof.legal_business_name,
                "address_line_1": gst_prof.address_line_1,
                "address_line_2": gst_prof.address_line_2,
                "city": gst_prof.city,
                "state": gst_prof.state,
                "state_code": gst_prof.state_code,
                "pincode": gst_prof.pincode,
                "gst_verification_status": gst_prof.gst_verification_status,
                "rejection_reason": gst_prof.rejection_reason,
            }
            if gst_prof
            else None,
        )
        await cache_set_json(cache_key, result.model_dump(mode="json"), ttl_seconds=60)
        return result

    @staticmethod
    async def list_company_history(db: AsyncSession, company_id: UUID) -> dict:
        payments = (
            await db.execute(
                select(BillingPayment)
                .options(selectinload(BillingPayment.plan), selectinload(BillingPayment.invoice))
                .where(BillingPayment.company_id == company_id)
                .order_by(BillingPayment.created_at.desc())
                .limit(100)
            )
        ).scalars().all()

        return {
            "total": len(payments),
            "items": [
                {
                    "payment_id": str(p.id),
                    "payment_code": p.payment_code,
                    "cashfree_order_id": p.cashfree_order_id,
                    "cashfree_payment_id": p.cashfree_payment_id,
                    "initiated_by_user_id": str(p.user_id) if p.user_id else None,
                    "plan_name": p.plan.name if p.plan else "Plan",
                    "billing_cycle": p.billing_cycle,
                    "base_amount_inr": float(p.base_amount_inr),
                    "discount_amount_inr": float(p.discount_amount_inr),
                    "taxable_amount_inr": float(p.taxable_amount_inr),
                    "cgst_amount_inr": float(p.cgst_amount_inr),
                    "sgst_amount_inr": float(p.sgst_amount_inr),
                    "igst_amount_inr": float(p.igst_amount_inr),
                    "total_amount_inr": float(p.total_amount_inr),
                    "status": p.status,
                    "refund_reason": p.refund_reason,
                    "paid_at": p.paid_at,
                    "created_at": p.created_at,
                    "invoice_id": str(p.invoice.id) if p.invoice else None,
                    "invoice_number": p.invoice.invoice_number if p.invoice else None,
                    "invoice_type": p.invoice.invoice_type if p.invoice else None,
                    "itc_eligible": p.invoice.itc_eligible if p.invoice else False,
                }
                for p in payments
            ],
        }