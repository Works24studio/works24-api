from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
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
from app.admin.modules.billing.service import AdminBillingService
from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError
from app.platform.modules.billing.invoice_pdf import build_tax_invoice_pdf
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.billing import BillingInvoice, BillingPayment
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/billing", tags=["Super Admin Billing, GST & Revenue"])

SUPER_ADMIN_BILLING_GUARD = require_admin_permission(PermissionCode.ADMIN_STAFF_MANAGE)


@router.get("/summary", response_model=AdminBillingSummaryResponse, status_code=status.HTTP_200_OK)
async def get_admin_billing_summary(
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.get_summary(db=db)


# --- Plans & Pricing ---
@router.get("/plans", status_code=status.HTTP_200_OK)
async def list_admin_plans(
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.list_plans(db=db)


@router.post("/plans", status_code=status.HTTP_201_CREATED)
async def create_admin_plan(
    payload: AdminPlanCreateRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.create_plan(db=db, admin_user=admin_user, payload=payload)


@router.patch("/plans/{plan_id}", status_code=status.HTTP_200_OK)
async def update_admin_plan(
    plan_id: UUID,
    payload: AdminPlanUpdateRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.update_plan(
        db=db, admin_user=admin_user, plan_id=plan_id, payload=payload
    )


# --- Subscriptions & Trials ---
@router.get("/subscriptions", status_code=status.HTTP_200_OK)
async def list_admin_subscriptions(
    status_filter: str | None = Query(default=None, alias="status"),
    is_trial: bool | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.list_subscriptions(
        db=db,
        status_filter=status_filter,
        is_trial=is_trial,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/subscriptions/{subscription_id}/action", status_code=status.HTTP_200_OK)
async def action_admin_subscription(
    subscription_id: UUID,
    payload: AdminSubscriptionActionRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.perform_subscription_action(
        db=db,
        admin_user=admin_user,
        subscription_id=subscription_id,
        payload=payload,
    )


# --- Payments, Invoices & Refunds ---
@router.get("/payments", status_code=status.HTTP_200_OK)
async def list_admin_payments(
    status_filter: str | None = Query(default=None, alias="status"),
    invoice_type: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.list_payments(
        db=db,
        status_filter=status_filter,
        invoice_type=invoice_type,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/payments/{payment_id}/refund", status_code=status.HTTP_200_OK)
async def refund_admin_payment(
    payment_id: UUID,
    payload: AdminRefundRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.initiate_payment_refund(
        db=db,
        admin_user=admin_user,
        payment_id=payment_id,
        payload=payload,
    )


@router.get("/invoices/{invoice_id}/download", status_code=status.HTTP_200_OK)
async def download_admin_invoice_pdf(
    invoice_id: UUID,
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    invoice = (
        await db.execute(
            select(BillingInvoice)
            .options(selectinload(BillingInvoice.payment).selectinload(BillingPayment.plan))
            .where(BillingInvoice.id == invoice_id)
        )
    ).scalar_one_or_none()
    if not invoice:
        raise ResourceNotFoundError("Tax invoice not found.")

    pdf_bytes = build_tax_invoice_pdf(
        invoice=invoice,
        payment=invoice.payment,
        plan_name=invoice.payment.plan.name if invoice.payment and invoice.payment.plan else "Subscription Plan",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{invoice.invoice_number}.pdf"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/invoices/{invoice_id}/resend", status_code=status.HTTP_200_OK)
async def resend_admin_invoice_email(
    invoice_id: UUID,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.resend_invoice_email(
        db=db, admin_user=admin_user, invoice_id=invoice_id
    )


# --- GST Verification Queue ---
@router.get("/gst-verifications", status_code=status.HTTP_200_OK)
async def list_admin_gst_verifications(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.list_gst_verifications(
        db=db,
        status_filter=status_filter,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/gst-verifications/{company_id}/review", status_code=status.HTTP_200_OK)
async def review_admin_gst_profile(
    company_id: UUID,
    payload: AdminGstReviewRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.review_gst_profile(
        db=db,
        admin_user=admin_user,
        company_id=company_id,
        payload=payload,
    )


# --- Credit Management ---
@router.get("/credits", status_code=status.HTTP_200_OK)
async def list_admin_credit_wallets(
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.list_credit_wallets(
        db=db, q=q, limit=limit, offset=offset
    )


@router.post("/credits/{company_id}/adjust", status_code=status.HTTP_200_OK)
async def adjust_admin_company_credits(
    company_id: UUID,
    payload: AdminCreditAdjustRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.adjust_company_credits(
        db=db,
        admin_user=admin_user,
        company_id=company_id,
        payload=payload,
    )


# --- Offers & Promo Coupons ---
@router.get("/coupons", status_code=status.HTTP_200_OK)
async def list_admin_coupons(
    include_deleted: bool = Query(default=False),
    _: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.list_coupons(db=db, include_deleted=include_deleted)


@router.post("/coupons", status_code=status.HTTP_201_CREATED)
async def create_admin_coupon(
    payload: AdminCouponCreateRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.create_coupon(
        db=db, admin_user=admin_user, payload=payload
    )


@router.patch("/coupons/{coupon_id}", status_code=status.HTTP_200_OK)
async def update_admin_coupon(
    coupon_id: UUID,
    payload: AdminCouponUpdateRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.update_coupon(
        db=db, admin_user=admin_user, coupon_id=coupon_id, payload=payload
    )


@router.post("/coupons/{coupon_id}/suspend", status_code=status.HTTP_200_OK)
async def suspend_admin_coupon(
    coupon_id: UUID,
    payload: AdminCouponSuspendRequest,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.suspend_coupon(
        db=db, admin_user=admin_user, coupon_id=coupon_id, payload=payload
    )


@router.delete("/coupons/{coupon_id}", status_code=status.HTTP_200_OK)
async def delete_admin_coupon(
    coupon_id: UUID,
    admin_user: User = Depends(SUPER_ADMIN_BILLING_GUARD),
    db: AsyncSession = Depends(get_db),
):
    return await AdminBillingService.delete_coupon(
        db=db, admin_user=admin_user, coupon_id=coupon_id
    )