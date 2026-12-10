import base64
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.admin.modules.billing.schemas import (
    AdminBillingSummaryResponse,
    AdminCouponCreateRequest,
    AdminCouponSuspendRequest,
    AdminCouponUpdateRequest,
    AdminCreditAdjustRequest,
    AdminGstReviewRequest,
    AdminPlanCreateRequest,
    AdminPlanUpdateRequest,
    AdminRefundRequest,
    AdminSubscriptionActionRequest,
)
from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete
from app.platform.modules.billing.cashfree_client import CashfreeClient
from app.platform.modules.billing.invoice_pdf import build_tax_invoice_pdf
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


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AdminBillingService:
    # ------------------------------------------------------------------
    # 1. EXECUTIVE SUMMARY KPIs
    # ------------------------------------------------------------------
    @staticmethod
    async def get_summary(db: AsyncSession) -> AdminBillingSummaryResponse:
        await seed_default_billing_plans(db)
        now = datetime.now(timezone.utc)
        last_30d = now - timedelta(days=30)

        pay_row = (
            await db.execute(
                select(
                    func.coalesce(
                        func.sum(case((BillingPayment.status == "PAID", BillingPayment.total_amount_inr), else_=0)),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    (BillingPayment.status == "PAID") & (BillingPayment.paid_at >= last_30d),
                                    BillingPayment.total_amount_inr,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    BillingPayment.status.in_(["REFUND_INITIATED", "REFUNDED"]),
                                    BillingPayment.total_amount_inr,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    BillingPayment.status == "PAID",
                                    BillingPayment.cgst_amount_inr
                                    + BillingPayment.sgst_amount_inr
                                    + BillingPayment.igst_amount_inr,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.count(case((BillingPayment.status == "PAID", 1))),
                )
            )
        ).one()

        sub_row = (
            await db.execute(
                select(
                    func.count(
                        case(
                            (
                                (CompanySubscription.status == "ACTIVE") & (CompanySubscription.is_trial.is_(False)),
                                1,
                            )
                        )
                    ),
                    func.count(case((CompanySubscription.status == "TRIAL_ACTIVE", 1))),
                    func.count(case((CompanySubscription.status == "TRIAL_EXPIRED", 1))),
                )
            )
        ).one()

        pending_gst = (
            await db.execute(
                select(func.count(CompanyGstProfile.id)).where(
                    CompanyGstProfile.gst_verification_status == "PENDING_ADMIN_REVIEW"
                )
            )
        ).scalar_one()

        active_coupons = (
            await db.execute(
                select(func.count(PromoCoupon.id)).where(
                    PromoCoupon.is_active.is_(True),
                    PromoCoupon.is_suspended.is_(False),
                    PromoCoupon.is_deleted.is_(False),
                )
            )
        ).scalar_one()

        return AdminBillingSummaryResponse(
            total_revenue_inr=round(float(pay_row[0] or 0), 2),
            monthly_revenue_inr=round(float(pay_row[1] or 0), 2),
            total_refunded_inr=round(float(pay_row[2] or 0), 2),
            total_gst_collected_inr=round(float(pay_row[3] or 0), 2),
            paid_orders_count=int(pay_row[4] or 0),
            active_paid_subscriptions=int(sub_row[0] or 0),
            active_trials_count=int(sub_row[1] or 0),
            expired_trials_count=int(sub_row[2] or 0),
            pending_gst_verifications=int(pending_gst or 0),
            active_coupons_count=int(active_coupons or 0),
        )

    # ------------------------------------------------------------------
    # 2. PLANS & PRICING MANAGEMENT
    # ------------------------------------------------------------------
    @staticmethod
    async def list_plans(db: AsyncSession) -> dict:
        await seed_default_billing_plans(db)
        plans = (
            await db.execute(select(BillingPlan).order_by(BillingPlan.sort_order.asc(), BillingPlan.created_at.asc()))
        ).scalars().all()

        sub_counts_rows = (
            await db.execute(
                select(CompanySubscription.plan_id, func.count(CompanySubscription.id))
                .where(CompanySubscription.status.in_(["ACTIVE", "TRIAL_ACTIVE"]))
                .group_by(CompanySubscription.plan_id)
            )
        ).all()
        active_map = {row[0]: int(row[1]) for row in sub_counts_rows}

        return {
            "total": len(plans),
            "items": [
                {
                    "id": str(p.id),
                    "code": p.code,
                    "name": p.name,
                    "tagline": p.tagline,
                    "price_monthly_inr": float(p.price_monthly_inr),
                    "price_annual_inr": float(p.price_annual_inr),
                    "trial_days": p.trial_days,
                    "job_post_credits": p.job_post_credits,
                    "resume_unlock_credits": p.resume_unlock_credits,
                    "validity_days": p.validity_days,
                    "features_json": p.features_json or [],
                    "is_popular": p.is_popular,
                    "is_active": p.is_active,
                    "sort_order": p.sort_order,
                    "active_subscribers": active_map.get(p.id, 0),
                    "created_at": p.created_at,
                }
                for p in plans
            ],
        }

    @staticmethod
    async def create_plan(
        db: AsyncSession,
        admin_user: User,
        payload: AdminPlanCreateRequest,
    ) -> dict:
        existing = (
            await db.execute(select(BillingPlan.id).where(BillingPlan.code == payload.code))
        ).scalar_one_or_none()
        if existing:
            raise Works24Exception(
                message=f"Plan code '{payload.code}' already exists.",
                status_code=409,
                code="PLAN_CODE_EXISTS",
            )

        plan = BillingPlan(**payload.model_dump())
        db.add(plan)
        await db.flush()

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_BILLING_PLAN_CREATED:{plan.code}",
            resource_type="BILLING_PLAN",
            resource_id=plan.id,
        )
        await db.commit()
        await db.refresh(plan)
        return {"id": str(plan.id), "code": plan.code, "name": plan.name, "is_active": plan.is_active}

    @staticmethod
    async def update_plan(
        db: AsyncSession,
        admin_user: User,
        plan_id: UUID,
        payload: AdminPlanUpdateRequest,
    ) -> dict:
        plan = (await db.execute(select(BillingPlan).where(BillingPlan.id == plan_id))).scalar_one_or_none()
        if not plan:
            raise ResourceNotFoundError("Billing plan not found.")

        updates = payload.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(plan, field, value)

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_BILLING_PLAN_UPDATED:{plan.code}",
            resource_type="BILLING_PLAN",
            resource_id=plan.id,
        )
        await db.commit()
        await db.refresh(plan)
        return {
            "id": str(plan.id),
            "code": plan.code,
            "name": plan.name,
            "price_monthly_inr": float(plan.price_monthly_inr),
            "price_annual_inr": float(plan.price_annual_inr),
            "is_active": plan.is_active,
        }

    # ------------------------------------------------------------------
    # 3. SUBSCRIPTIONS & TRIAL GOVERNANCE
    # ------------------------------------------------------------------
    @staticmethod
    async def list_subscriptions(
        db: AsyncSession,
        status_filter: str | None = None,
        is_trial: bool | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        stmt = (
            select(CompanySubscription, Company, BillingPlan, User)
            .join(Company, Company.id == CompanySubscription.company_id)
            .join(BillingPlan, BillingPlan.id == CompanySubscription.plan_id)
            .outerjoin(User, User.id == CompanySubscription.initiated_by_user_id)
        )

        if status_filter:
            stmt = stmt.where(CompanySubscription.status == status_filter.upper())
        if is_trial is not None:
            stmt = stmt.where(CompanySubscription.is_trial.is_(is_trial))
        if q and q.strip():
            like_q = f"%{_escape_like(q.strip())}%"
            stmt = stmt.where(
                or_(
                    Company.name.ilike(like_q, escape="\\"),
                    Company.work_email.ilike(like_q, escape="\\"),
                    User.email.ilike(like_q, escape="\\"),
                    BillingPlan.name.ilike(like_q, escape="\\"),
                )
            )

        total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await db.execute(
                stmt.order_by(CompanySubscription.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()

        return {
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "subscription_id": str(sub.id),
                    "company_id": str(comp.id),
                    "company_name": comp.name,
                    "company_email": comp.work_email,
                    "initiated_by_user_id": str(user.id) if user else None,
                    "initiated_by_email": user.email if user else None,
                    "plan_code": plan.code,
                    "plan_name": plan.name,
                    "billing_cycle": sub.billing_cycle,
                    "status": sub.status,
                    "is_trial": sub.is_trial,
                    "trial_started_at": sub.trial_started_at,
                    "trial_ends_at": sub.trial_ends_at,
                    "current_period_start": sub.current_period_start,
                    "current_period_end": sub.current_period_end,
                    "reminder_count": sub.reminder_count,
                    "last_reminder_sent_at": sub.last_reminder_sent_at,
                    "created_at": sub.created_at,
                }
                for sub, comp, plan, user in rows
            ],
        }

    @staticmethod
    async def perform_subscription_action(
        db: AsyncSession,
        admin_user: User,
        subscription_id: UUID,
        payload: AdminSubscriptionActionRequest,
    ) -> dict:
        sub = (
            await db.execute(
                select(CompanySubscription)
                .options(selectinload(CompanySubscription.plan))
                .where(CompanySubscription.id == subscription_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not sub:
            raise ResourceNotFoundError("Subscription not found.")

        company = (await db.execute(select(Company).where(Company.id == sub.company_id))).scalar_one()
        now = datetime.now(timezone.utc)
        email_sent = False

        if payload.action == "EXTEND_DAYS":
            if not payload.extend_days:
                raise Works24Exception(
                    message="extend_days is required for EXTEND_DAYS action.",
                    status_code=400,
                    code="MISSING_EXTEND_DAYS",
                )
            base_end = max(sub.current_period_end, now)
            new_end = base_end + timedelta(days=payload.extend_days)
            sub.current_period_end = new_end
            if sub.is_trial:
                sub.trial_ends_at = new_end
                sub.status = "TRIAL_ACTIVE"
            else:
                sub.status = "ACTIVE"
        elif payload.action == "ACTIVATE":
            sub.status = "TRIAL_ACTIVE" if sub.is_trial else "ACTIVE"
            if sub.current_period_end <= now:
                sub.current_period_end = now + timedelta(days=payload.extend_days or 30)
                if sub.is_trial:
                    sub.trial_ends_at = sub.current_period_end
        elif payload.action == "CANCEL":
            sub.status = "TRIAL_EXPIRED" if sub.is_trial else "CANCELLED"
            sub.current_period_end = now
            if sub.is_trial:
                sub.trial_ends_at = now
        elif payload.action == "SEND_REMINDER":
            if company.work_email:
                upgrade_url = f"{settings.EMPLOYER_PORTAL_URL}/pricing"
                try:
                    await send_email(
                        to_email=company.work_email,
                        subject="Action Required: Complete Your Works24 Subscription Payment",
                        html_body=(
                            f"<p>Hello {company.representative_name or company.name},</p>"
                            f"<p>This is a reminder from <strong>{settings.WORKS24_BRAND_NAME}</strong> to complete your "
                            "subscription payment to keep uninterrupted access to your hiring workspace.</p>"
                            f'<p><a href="{upgrade_url}"><strong>Choose a Plan &amp; Complete Payment</strong></a></p>'
                        ),
                    )
                    sub.last_reminder_sent_at = now
                    sub.reminder_count += 1
                    email_sent = True
                except Exception:
                    email_sent = False

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_SUBSCRIPTION_{payload.action}:{payload.reason[:80]}",
            resource_type="COMPANY_SUBSCRIPTION",
            resource_id=sub.id,
        )
        await db.commit()
        await cache_delete(f"billing:entitlement:{sub.company_id}")

        return {
            "subscription_id": str(sub.id),
            "status": sub.status,
            "current_period_end": sub.current_period_end,
            "trial_ends_at": sub.trial_ends_at,
            "email_sent": email_sent,
        }

    # ------------------------------------------------------------------
    # 4. PAYMENTS, INVOICES & SECURE REFUND ENGINE
    # ------------------------------------------------------------------
    @staticmethod
    async def list_payments(
        db: AsyncSession,
        status_filter: str | None = None,
        invoice_type: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        stmt = (
            select(BillingPayment, Company, BillingPlan, BillingInvoice, User)
            .join(Company, Company.id == BillingPayment.company_id)
            .join(BillingPlan, BillingPlan.id == BillingPayment.plan_id)
            .outerjoin(BillingInvoice, BillingInvoice.payment_id == BillingPayment.id)
            .outerjoin(User, User.id == BillingPayment.user_id)
        )

        if status_filter:
            stmt = stmt.where(BillingPayment.status == status_filter.upper())
        if invoice_type:
            stmt = stmt.where(BillingInvoice.invoice_type == invoice_type.upper())
        if q and q.strip():
            like_q = f"%{_escape_like(q.strip())}%"
            stmt = stmt.where(
                or_(
                    BillingPayment.payment_code.ilike(like_q, escape="\\"),
                    BillingPayment.cashfree_order_id.ilike(like_q, escape="\\"),
                    BillingPayment.cashfree_payment_id.ilike(like_q, escape="\\"),
                    BillingInvoice.invoice_number.ilike(like_q, escape="\\"),
                    BillingInvoice.buyer_gstin.ilike(like_q, escape="\\"),
                    Company.name.ilike(like_q, escape="\\"),
                    User.email.ilike(like_q, escape="\\"),
                )
            )

        total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await db.execute(
                stmt.order_by(BillingPayment.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()

        return {
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "payment_id": str(pay.id),
                    "payment_code": pay.payment_code,
                    "cashfree_order_id": pay.cashfree_order_id,
                    "cashfree_payment_id": pay.cashfree_payment_id,
                    "company_id": str(comp.id),
                    "company_name": comp.name,
                    "company_email": comp.work_email,
                    "initiated_by_user_id": str(user.id) if user else None,
                    "initiated_by_email": user.email if user else None,
                    "plan_code": plan.code,
                    "plan_name": plan.name,
                    "billing_cycle": pay.billing_cycle,
                    "is_trial_payment": pay.is_trial_payment,
                    "base_amount_inr": float(pay.base_amount_inr),
                    "discount_amount_inr": float(pay.discount_amount_inr),
                    "taxable_amount_inr": float(pay.taxable_amount_inr),
                    "cgst_amount_inr": float(pay.cgst_amount_inr),
                    "sgst_amount_inr": float(pay.sgst_amount_inr),
                    "igst_amount_inr": float(pay.igst_amount_inr),
                    "total_amount_inr": float(pay.total_amount_inr),
                    "status": pay.status,
                    "refund_id": pay.refund_id,
                    "refund_reason": pay.refund_reason,
                    "paid_at": pay.paid_at,
                    "created_at": pay.created_at,
                    "invoice_id": str(inv.id) if inv else None,
                    "invoice_number": inv.invoice_number if inv else None,
                    "invoice_type": inv.invoice_type if inv else None,
                    "invoice_status": inv.status if inv else None,
                    "itc_eligible": inv.itc_eligible if inv else False,
                    "buyer_gstin": inv.buyer_gstin if inv else None,
                }
                for pay, comp, plan, inv, user in rows
            ],
        }

    @staticmethod
    async def initiate_payment_refund(
        db: AsyncSession,
        admin_user: User,
        payment_id: UUID,
        payload: AdminRefundRequest,
    ) -> dict:
        payment = (
            await db.execute(
                select(BillingPayment)
                .options(selectinload(BillingPayment.plan), selectinload(BillingPayment.invoice))
                .where(BillingPayment.id == payment_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not payment:
            raise ResourceNotFoundError("Payment record not found.")

        if payment.status in ("REFUND_INITIATED", "REFUNDED"):
            raise Works24Exception(
                message=f"Payment {payment.payment_code} has already been refunded ({payment.refund_id}).",
                status_code=409,
                code="ALREADY_REFUNDED",
            )
        if payment.status != "PAID":
            raise Works24Exception(
                message="Only PAID transactions can be refunded.",
                status_code=400,
                code="PAYMENT_NOT_REFUNDABLE",
            )

        refund_id = f"REF-{payment.payment_code}"
        cf_response = await CashfreeClient.create_refund(
            order_id=payment.cashfree_order_id,
            refund_id=refund_id,
            refund_amount=payment.total_amount_inr,
            refund_note=payload.reason,
        )

        payment.status = "REFUNDED"
        payment.refund_id = refund_id
        payment.refund_reason = payload.reason
        payment.gateway_payload_json = {
            **(payment.gateway_payload_json or {}),
            "refund_response": cf_response,
        }

        if payment.invoice:
            payment.invoice.status = "VOIDED_REFUNDED"

        if payload.revoke_subscription_and_credits:
            if payment.subscription_id:
                sub = (
                    await db.execute(
                        select(CompanySubscription).where(CompanySubscription.id == payment.subscription_id)
                    )
                ).scalar_one_or_none()
                if sub:
                    sub.status = "TRIAL_EXPIRED" if sub.is_trial else "CANCELLED"
                    sub.current_period_end = datetime.now(timezone.utc)

            wallet = (
                await db.execute(
                    select(CompanyCreditWallet)
                    .where(CompanyCreditWallet.company_id == payment.company_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if wallet and payment.plan:
                job_deduct = min(wallet.job_credits_balance, payment.plan.job_post_credits)
                res_deduct = min(wallet.resume_credits_balance, payment.plan.resume_unlock_credits)
                if job_deduct > 0:
                    wallet.job_credits_balance -= job_deduct
                    db.add(
                        CompanyCreditLedger(
                            company_id=payment.company_id,
                            actor_user_id=admin_user.id,
                            credit_type="JOB_CREDIT",
                            delta=-job_deduct,
                            balance_after=wallet.job_credits_balance,
                            reason=f"Refund Reversal ({payment.payment_code}): {payload.reason[:120]}",
                            reference_id=refund_id,
                        )
                    )
                if res_deduct > 0:
                    wallet.resume_credits_balance -= res_deduct
                    db.add(
                        CompanyCreditLedger(
                            company_id=payment.company_id,
                            actor_user_id=admin_user.id,
                            credit_type="RESUME_CREDIT",
                            delta=-res_deduct,
                            balance_after=wallet.resume_credits_balance,
                            reason=f"Refund Reversal ({payment.payment_code}): {payload.reason[:120]}",
                            reference_id=refund_id,
                        )
                    )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_BILLING_REFUND:{payment.payment_code}:{refund_id}",
            resource_type="BILLING_PAYMENT",
            resource_id=payment.id,
        )
        await db.commit()
        await cache_delete(f"billing:entitlement:{payment.company_id}")

        email_sent = False
        company = (await db.execute(select(Company).where(Company.id == payment.company_id))).scalar_one_or_none()
        if company and company.work_email:
            try:
                await send_email(
                    to_email=company.work_email,
                    subject=f"Works24 (VAM) Refund Processed — {payment.payment_code}",
                    html_body=(
                        f"<p>Hello {company.representative_name or company.name},</p>"
                        f"<p>A refund of <strong>₹{payment.total_amount_inr:,.2f}</strong> has been initiated for "
                        f"Payment <strong>{payment.payment_code}</strong> via Cashfree.</p>"
                        f"<p><strong>Refund Reference:</strong> {refund_id}<br/>"
                        f"<strong>Reason:</strong> {payload.reason}</p>"
                        "<p>Refunds typically reflect in your original payment source within 5–7 business days. "
                        "The corresponding tax invoice has been marked voided.</p>"
                    ),
                )
                email_sent = True
            except Exception:
                email_sent = False

        return {
            "payment_id": str(payment.id),
            "payment_code": payment.payment_code,
            "status": payment.status,
            "refund_id": refund_id,
            "refunded_amount_inr": float(payment.total_amount_inr),
            "email_sent": email_sent,
        }

    @staticmethod
    async def resend_invoice_email(db: AsyncSession, admin_user: User, invoice_id: UUID) -> dict:
        invoice = (
            await db.execute(
                select(BillingInvoice)
                .options(selectinload(BillingInvoice.payment).selectinload(BillingPayment.plan))
                .where(BillingInvoice.id == invoice_id)
            )
        ).scalar_one_or_none()
        if not invoice:
            raise ResourceNotFoundError("Tax invoice not found.")

        company = (await db.execute(select(Company).where(Company.id == invoice.company_id))).scalar_one_or_none()
        payer = (
            await db.execute(select(User).where(User.id == invoice.user_id))
        ).scalar_one_or_none() if invoice.user_id else None

        recipient = (company.work_email if company else None) or (payer.email if payer else None)
        if not recipient:
            raise Works24Exception(
                message="No recipient email address found for this organisation.",
                status_code=400,
                code="NO_RECIPIENT_EMAIL",
            )

        plan_name = (
            invoice.payment.plan.name if invoice.payment and invoice.payment.plan else "Subscription Plan"
        )
        pdf_bytes = build_tax_invoice_pdf(invoice=invoice, payment=invoice.payment, plan_name=plan_name)

        await send_email(
            to_email=recipient,
            subject=f"Works24 (VAM) Tax Invoice {invoice.invoice_number} (Copy)",
            html_body=(
                f"<p>Hello {invoice.buyer_legal_name},</p>"
                f"<p>Please find attached your Tax Invoice <strong>{invoice.invoice_number}</strong> "
                f"for <strong>{plan_name}</strong> (Total: ₹{invoice.total_inr:,.2f}).</p>"
            ),
            attachments=[
                {
                    "filename": f"{invoice.invoice_number}.pdf",
                    "content": base64.b64encode(pdf_bytes).decode("utf-8"),
                }
            ],
        )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_INVOICE_RESENT:{invoice.invoice_number}",
            resource_type="BILLING_INVOICE",
            resource_id=invoice.id,
        )
        await db.commit()
        return {"invoice_number": invoice.invoice_number, "sent_to": recipient}

    # ------------------------------------------------------------------
    # 5. GST VERIFICATION QUEUE & REJECT-WITH-REFUND WORKFLOW
    # ------------------------------------------------------------------
    @staticmethod
    async def list_gst_verifications(
        db: AsyncSession,
        status_filter: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        stmt = (
            select(CompanyGstProfile, Company)
            .join(Company, Company.id == CompanyGstProfile.company_id)
            .where(CompanyGstProfile.has_gst.is_(True))
        )
        if status_filter:
            stmt = stmt.where(CompanyGstProfile.gst_verification_status == status_filter.upper())
        if q and q.strip():
            like_q = f"%{_escape_like(q.strip())}%"
            stmt = stmt.where(
                or_(
                    CompanyGstProfile.gstin.ilike(like_q, escape="\\"),
                    CompanyGstProfile.legal_business_name.ilike(like_q, escape="\\"),
                    Company.name.ilike(like_q, escape="\\"),
                    Company.work_email.ilike(like_q, escape="\\"),
                )
            )

        total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await db.execute(
                stmt.order_by(CompanyGstProfile.updated_at.desc()).limit(limit).offset(offset)
            )
        ).all()

        company_ids = [comp.id for _, comp in rows]
        paid_b2b_map: dict[UUID, dict] = {}
        if company_ids:
            latest_payments = (
                await db.execute(
                    select(BillingPayment)
                    .options(selectinload(BillingPayment.invoice))
                    .where(
                        BillingPayment.company_id.in_(company_ids),
                        BillingPayment.status == "PAID",
                    )
                    .order_by(BillingPayment.paid_at.desc())
                )
            ).scalars().all()
            for p in latest_payments:
                if p.company_id not in paid_b2b_map:
                    paid_b2b_map[p.company_id] = {
                        "payment_id": str(p.id),
                        "payment_code": p.payment_code,
                        "total_amount_inr": float(p.total_amount_inr),
                        "invoice_number": p.invoice.invoice_number if p.invoice else None,
                    }

        return {
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "company_id": str(comp.id),
                    "company_name": comp.name,
                    "company_email": comp.work_email,
                    "gstin": prof.gstin,
                    "legal_business_name": prof.legal_business_name,
                    "address_line_1": prof.address_line_1,
                    "address_line_2": prof.address_line_2,
                    "city": prof.city,
                    "state": prof.state,
                    "state_code": prof.state_code,
                    "pincode": prof.pincode,
                    "gst_verification_status": prof.gst_verification_status,
                    "rejection_reason": prof.rejection_reason,
                    "verified_at": prof.verified_at,
                    "updated_at": prof.updated_at,
                    "latest_paid_order": paid_b2b_map.get(comp.id),
                }
                for prof, comp in rows
            ],
        }

    @staticmethod
    async def review_gst_profile(
        db: AsyncSession,
        admin_user: User,
        company_id: UUID,
        payload: AdminGstReviewRequest,
    ) -> dict:
        gst_prof = (
            await db.execute(
                select(CompanyGstProfile)
                .where(CompanyGstProfile.company_id == company_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not gst_prof or not gst_prof.has_gst:
            raise ResourceNotFoundError("GST profile not found for this organisation.")

        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one()
        now = datetime.now(timezone.utc)

        if payload.decision == "VERIFIED":
            gst_prof.gst_verification_status = "VERIFIED"
            gst_prof.rejection_reason = None
            gst_prof.verified_by_admin_id = admin_user.id
            gst_prof.verified_at = now

            await log_audit_event(
                db=db,
                actor_user_id=admin_user.id,
                action=f"ADMIN_GST_VERIFIED:{gst_prof.gstin}",
                resource_type="COMPANY_GST_PROFILE",
                resource_id=gst_prof.id,
            )
            await db.commit()
            await cache_delete(f"billing:entitlement:{company_id}")

            if company.work_email:
                try:
                    await send_email(
                        to_email=company.work_email,
                        subject=f"Works24 (VAM): GSTIN {gst_prof.gstin} Verified for B2B ITC",
                        html_body=(
                            f"<p>Hello {company.representative_name or company.name},</p>"
                            f"<p>Your GSTIN <strong>{gst_prof.gstin}</strong> ({gst_prof.legal_business_name}) has been "
                            "verified by our compliance team. Your B2B Tax Invoices are eligible for Input Tax Credit "
                            "under Section 16 of the CGST Act.</p>"
                        ),
                    )
                except Exception:
                    pass

            return {
                "company_id": str(company_id),
                "gstin": gst_prof.gstin,
                "gst_verification_status": "VERIFIED",
                "refunded_payments": [],
            }

        reason = (payload.rejection_reason or "").strip()
        if len(reason) < 5:
            raise Works24Exception(
                message="A detailed rejection reason (at least 5 characters) is required when rejecting GSTIN details.",
                status_code=400,
                code="REJECTION_REASON_REQUIRED",
            )

        gst_prof.gst_verification_status = "REJECTED"
        gst_prof.rejection_reason = reason
        gst_prof.verified_by_admin_id = admin_user.id
        gst_prof.verified_at = now

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_GST_REJECTED:{gst_prof.gstin}:{reason[:80]}",
            resource_type="COMPANY_GST_PROFILE",
            resource_id=gst_prof.id,
        )
        await db.commit()

        refunded_list: list[dict] = []
        if payload.auto_refund_paid_b2b_orders:
            paid_b2b_payments = (
                await db.execute(
                    select(BillingPayment)
                    .join(BillingInvoice, BillingInvoice.payment_id == BillingPayment.id)
                    .where(
                        BillingPayment.company_id == company_id,
                        BillingPayment.status == "PAID",
                        BillingInvoice.invoice_type == "B2B_TAX_INVOICE",
                    )
                )
            ).scalars().all()

            for pay in paid_b2b_payments:
                res = await AdminBillingService.initiate_payment_refund(
                    db=db,
                    admin_user=admin_user,
                    payment_id=pay.id,
                    payload=AdminRefundRequest(
                        reason=f"GSTIN verification rejected: {reason}",
                        revoke_subscription_and_credits=True,
                    ),
                )
                refunded_list.append(res)

        await cache_delete(f"billing:entitlement:{company_id}")

        if company.work_email:
            checkout_url = f"{settings.EMPLOYER_PORTAL_URL}/pricing"
            try:
                await send_email(
                    to_email=company.work_email,
                    subject="Action Required: Works24 (VAM) GSTIN Verification Discrepancy & Refund Notice",
                    html_body=(
                        f"<p>Hello {company.representative_name or company.name},</p>"
                        f"<p>During verification of your GSTIN <strong>{gst_prof.gstin}</strong>, "
                        f"our compliance team found the following issue:</p>"
                        f"<p><strong>Reason:</strong> {reason}</p>"
                        "<p>In accordance with GST B2B compliance rules, any associated B2B payment has been "
                        "queued for refund to your original payment method and the B2B invoice has been voided.</p>"
                        f'<p>Please correct your GST details and re-subscribe here: <a href="{checkout_url}"><strong>Update GST &amp; Complete Payment</strong></a></p>'
                    ),
                )
            except Exception:
                pass

        return {
            "company_id": str(company_id),
            "gstin": gst_prof.gstin,
            "gst_verification_status": "REJECTED",
            "rejection_reason": reason,
            "refunded_payments": refunded_list,
        }

    # ------------------------------------------------------------------
    # 6. CREDIT WALLETS & LEDGER
    # ------------------------------------------------------------------
    @staticmethod
    async def list_credit_wallets(
        db: AsyncSession,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        stmt = select(Company, CompanyCreditWallet).outerjoin(
            CompanyCreditWallet, CompanyCreditWallet.company_id == Company.id
        )
        if q and q.strip():
            like_q = f"%{_escape_like(q.strip())}%"
            stmt = stmt.where(
                or_(
                    Company.name.ilike(like_q, escape="\\"),
                    Company.work_email.ilike(like_q, escape="\\"),
                )
            )

        total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = (
            await db.execute(
                stmt.order_by(Company.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()

        recent_ledger_rows = (
            await db.execute(
                select(CompanyCreditLedger, Company)
                .join(Company, Company.id == CompanyCreditLedger.company_id)
                .order_by(CompanyCreditLedger.created_at.desc())
                .limit(30)
            )
        ).all()

        return {
            "total": int(total),
            "wallets": [
                {
                    "company_id": str(comp.id),
                    "company_name": comp.name,
                    "company_email": comp.work_email,
                    "job_credits_balance": wallet.job_credits_balance if wallet else 0,
                    "resume_credits_balance": wallet.resume_credits_balance if wallet else 0,
                    "updated_at": wallet.updated_at if wallet else comp.created_at,
                }
                for comp, wallet in rows
            ],
            "recent_ledger": [
                {
                    "id": str(entry.id),
                    "company_id": str(comp.id),
                    "company_name": comp.name,
                    "credit_type": entry.credit_type,
                    "delta": entry.delta,
                    "balance_after": entry.balance_after,
                    "reason": entry.reason,
                    "reference_id": entry.reference_id,
                    "created_at": entry.created_at,
                }
                for entry, comp in recent_ledger_rows
            ],
        }

    @staticmethod
    async def adjust_company_credits(
        db: AsyncSession,
        admin_user: User,
        company_id: UUID,
        payload: AdminCreditAdjustRequest,
    ) -> dict:
        company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if not company:
            raise ResourceNotFoundError("Company not found.")

        wallet = (
            await db.execute(
                select(CompanyCreditWallet)
                .where(CompanyCreditWallet.company_id == company_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not wallet:
            wallet = CompanyCreditWallet(company_id=company_id)
            db.add(wallet)
            await db.flush()

        if payload.credit_type == "JOB_CREDIT":
            new_balance = wallet.job_credits_balance + payload.delta
            if new_balance < 0:
                raise Works24Exception(
                    message=f"Cannot deduct {abs(payload.delta)} job credits (current balance: {wallet.job_credits_balance}).",
                    status_code=400,
                    code="INSUFFICIENT_CREDITS",
                )
            wallet.job_credits_balance = new_balance
        else:
            new_balance = wallet.resume_credits_balance + payload.delta
            if new_balance < 0:
                raise Works24Exception(
                    message=f"Cannot deduct {abs(payload.delta)} resume credits (current balance: {wallet.resume_credits_balance}).",
                    status_code=400,
                    code="INSUFFICIENT_CREDITS",
                )
            wallet.resume_credits_balance = new_balance

        db.add(
            CompanyCreditLedger(
                company_id=company_id,
                actor_user_id=admin_user.id,
                credit_type=payload.credit_type,
                delta=payload.delta,
                balance_after=new_balance,
                reason=f"Admin Adjustment: {payload.reason}",
                reference_id=f"ADM-{str(admin_user.id)[:8].upper()}",
            )
        )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_CREDIT_ADJUST:{payload.credit_type}:{payload.delta}",
            resource_type="COMPANY_CREDIT_WALLET",
            resource_id=wallet.id,
        )
        await db.commit()
        await cache_delete(f"billing:entitlement:{company_id}")

        return {
            "company_id": str(company_id),
            "job_credits_balance": wallet.job_credits_balance,
            "resume_credits_balance": wallet.resume_credits_balance,
        }

    # ------------------------------------------------------------------
    # 7. OFFERS & PROMO COUPONS (CREATE, UPDATE, SUSPEND, DELETE)
    # ------------------------------------------------------------------
    @staticmethod
    async def list_coupons(db: AsyncSession, include_deleted: bool = False) -> dict:
        stmt = select(PromoCoupon)
        if not include_deleted:
            stmt = stmt.where(PromoCoupon.is_deleted.is_(False))
        coupons = (await db.execute(stmt.order_by(PromoCoupon.created_at.desc()))).scalars().all()
        return {
            "total": len(coupons),
            "items": [
                {
                    "id": str(c.id),
                    "code": c.code,
                    "description": c.description,
                    "discount_type": c.discount_type,
                    "discount_value": float(c.discount_value),
                    "max_discount_inr": float(c.max_discount_inr) if c.max_discount_inr is not None else None,
                    "min_order_inr": float(c.min_order_inr),
                    "usage_limit": c.usage_limit,
                    "used_count": c.used_count,
                    "valid_until": c.valid_until,
                    "show_at_checkout": c.show_at_checkout,
                    "is_active": c.is_active,
                    "is_suspended": c.is_suspended,
                    "suspended_reason": c.suspended_reason,
                    "suspended_at": c.suspended_at,
                    "is_deleted": c.is_deleted,
                    "deleted_at": c.deleted_at,
                    "created_at": c.created_at,
                }
                for c in coupons
            ],
        }

    @staticmethod
    async def create_coupon(
        db: AsyncSession,
        admin_user: User,
        payload: AdminCouponCreateRequest,
    ) -> dict:
        if payload.discount_type == "PERCENT" and payload.discount_value > Decimal("100.00"):
            raise Works24Exception(
                message="Percentage discount cannot exceed 100%.",
                status_code=400,
                code="INVALID_PERCENT_DISCOUNT",
            )

        existing = (
            await db.execute(select(PromoCoupon.id).where(PromoCoupon.code == payload.code))
        ).scalar_one_or_none()
        if existing:
            raise Works24Exception(
                message=f"Coupon code '{payload.code}' already exists.",
                status_code=409,
                code="COUPON_EXISTS",
            )

        coupon = PromoCoupon(**payload.model_dump())
        db.add(coupon)
        await db.flush()

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_COUPON_CREATED:{coupon.code}",
            resource_type="PROMO_COUPON",
            resource_id=coupon.id,
        )
        await db.commit()
        await db.refresh(coupon)
        return {
            "id": str(coupon.id),
            "code": coupon.code,
            "is_active": coupon.is_active,
            "show_at_checkout": coupon.show_at_checkout,
        }

    @staticmethod
    async def update_coupon(
        db: AsyncSession,
        admin_user: User,
        coupon_id: UUID,
        payload: AdminCouponUpdateRequest,
    ) -> dict:
        coupon = (await db.execute(select(PromoCoupon).where(PromoCoupon.id == coupon_id))).scalar_one_or_none()
        if not coupon or coupon.is_deleted:
            raise ResourceNotFoundError("Promo coupon not found.")

        updates = payload.model_dump(exclude_unset=True)
        next_type = updates.get("discount_type", coupon.discount_type)
        next_val = updates.get("discount_value", coupon.discount_value)
        if next_type == "PERCENT" and next_val > Decimal("100.00"):
            raise Works24Exception(
                message="Percentage discount cannot exceed 100%.",
                status_code=400,
                code="INVALID_PERCENT_DISCOUNT",
            )

        for field, value in updates.items():
            setattr(coupon, field, value)

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_COUPON_UPDATED:{coupon.code}",
            resource_type="PROMO_COUPON",
            resource_id=coupon.id,
        )
        await db.commit()
        await db.refresh(coupon)
        return {
            "id": str(coupon.id),
            "code": coupon.code,
            "is_active": coupon.is_active,
            "is_suspended": coupon.is_suspended,
            "show_at_checkout": coupon.show_at_checkout,
        }

    @staticmethod
    async def suspend_coupon(
        db: AsyncSession,
        admin_user: User,
        coupon_id: UUID,
        payload: AdminCouponSuspendRequest,
    ) -> dict:
        coupon = (
            await db.execute(
                select(PromoCoupon).where(PromoCoupon.id == coupon_id).with_for_update()
            )
        ).scalar_one_or_none()
        if not coupon or coupon.is_deleted:
            raise ResourceNotFoundError("Promo coupon not found.")

        if payload.suspend:
            reason = (payload.reason or "").strip()
            if len(reason) < 3:
                raise Works24Exception(
                    message="Please provide a suspension reason (at least 3 characters).",
                    status_code=400,
                    code="SUSPENSION_REASON_REQUIRED",
                )
            coupon.is_suspended = True
            coupon.suspended_reason = reason
            coupon.suspended_at = datetime.now(timezone.utc)
            action_tag = f"ADMIN_COUPON_SUSPENDED:{coupon.code}:{reason[:80]}"
        else:
            coupon.is_suspended = False
            coupon.suspended_reason = None
            coupon.suspended_at = None
            action_tag = f"ADMIN_COUPON_UNSUSPENDED:{coupon.code}"

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=action_tag,
            resource_type="PROMO_COUPON",
            resource_id=coupon.id,
        )
        await db.commit()
        await db.refresh(coupon)
        return {
            "id": str(coupon.id),
            "code": coupon.code,
            "is_suspended": coupon.is_suspended,
            "suspended_reason": coupon.suspended_reason,
            "suspended_at": coupon.suspended_at,
        }

    @staticmethod
    async def delete_coupon(
        db: AsyncSession,
        admin_user: User,
        coupon_id: UUID,
    ) -> dict:
        coupon = (
            await db.execute(
                select(PromoCoupon).where(PromoCoupon.id == coupon_id).with_for_update()
            )
        ).scalar_one_or_none()
        if not coupon or coupon.is_deleted:
            raise ResourceNotFoundError("Promo coupon not found.")

        code = coupon.code
        has_redemptions = (
            await db.execute(
                select(PromoCouponRedemption.id)
                .where(PromoCouponRedemption.coupon_id == coupon.id)
                .limit(1)
            )
        ).scalar_one_or_none() is not None
        has_payments = (
            await db.execute(
                select(BillingPayment.id)
                .where(BillingPayment.coupon_id == coupon.id)
                .limit(1)
            )
        ).scalar_one_or_none() is not None

        if coupon.used_count > 0 or has_redemptions or has_payments:
            # Soft-delete to preserve payment & GST invoice audit history
            coupon.is_deleted = True
            coupon.deleted_at = datetime.now(timezone.utc)
            coupon.is_active = False
            coupon.is_suspended = True
            coupon.show_at_checkout = False
            delete_mode = "SOFT_DELETED"
        else:
            await db.delete(coupon)
            delete_mode = "HARD_DELETED"

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_COUPON_{delete_mode}:{code}",
            resource_type="PROMO_COUPON",
            resource_id=coupon_id,
        )
        await db.commit()
        return {"id": str(coupon_id), "code": code, "delete_mode": delete_mode}