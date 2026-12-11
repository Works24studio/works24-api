from uuid import UUID
from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.platform.modules.billing.gst_service import lookup_gstin_details
from app.platform.modules.billing.invoice_pdf import build_tax_invoice_pdf
from app.platform.modules.billing.schemas import (
    BillingStatusResponse,
    CheckoutQuoteRequest,
    CreateCheckoutOrderRequest,
)
from app.platform.modules.billing.service import PlatformBillingService
from app.shared.guards.platform_guard import (
    CompanyScopedPrincipal,
    get_current_platform_user,
    require_company_permission,
)
from app.shared.models.billing import BillingInvoice, BillingPayment
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/billing", tags=["Platform Billing, GST & Cashfree Checkout"])


@router.get("/plans", status_code=status.HTTP_200_OK)
async def get_public_or_company_plans(
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    db: AsyncSession = Depends(get_db),
):
    comp_uuid: UUID | None = None
    if x_company_id:
        try:
            comp_uuid = UUID(x_company_id)
        except ValueError:
            comp_uuid = None
    return await PlatformBillingService.list_plans(db=db, company_id=comp_uuid)


@router.post("/free/activate", status_code=status.HTTP_200_OK)
async def activate_company_free_plan(
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.activate_free_plan(
        db=db,
        user=principal.user,
        company_id=principal.company_id,
    )


@router.get("/gstin/lookup", status_code=status.HTTP_200_OK)
async def lookup_gstin(
    gstin: str = Query(..., min_length=15, max_length=15),
    company_name: str = Query(default=""),
    city: str = Query(default=""),
    _: User = Depends(get_current_platform_user),
):
    try:
        return await lookup_gstin_details(
            raw_gstin=gstin,
            fallback_company_name=company_name,
            fallback_city=city,
        )
    except ValueError as exc:
        raise Works24Exception(message=str(exc), status_code=400, code="INVALID_GSTIN") from exc


@router.get("/status", response_model=BillingStatusResponse, status_code=status.HTTP_200_OK)
async def get_company_billing_status(
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.get_company_billing_status(db=db, company_id=principal.company_id)


@router.get("/coupons/available", status_code=status.HTTP_200_OK)
async def get_available_checkout_coupons(
    plan_code: str | None = Query(default=None),
    billing_cycle: str = Query(default="MONTHLY"),
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.list_available_coupons_for_checkout(
        db=db,
        company_id=principal.company_id,
        user_id=principal.user.id,
        plan_code=plan_code,
        billing_cycle=billing_cycle,
    )


@router.post("/coupons/validate", status_code=status.HTTP_200_OK)
async def validate_promo_coupon(
    payload: CheckoutQuoteRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    if not payload.coupon_code or not payload.coupon_code.strip():
        raise Works24Exception(
            message="Please enter a promo coupon code to validate.",
            status_code=400,
            code="COUPON_REQUIRED",
        )
    quote = await PlatformBillingService.calculate_quote(
        db=db,
        company_id=principal.company_id,
        user_id=principal.user.id,
        payload=payload,
    )
    return {
        "valid": True,
        "coupon_code": quote["coupon_code"],
        "discount_amount_inr": quote["discount_amount_inr"],
        "taxable_amount_inr": quote["taxable_amount_inr"],
        "total_amount_inr": quote["total_amount_inr"],
        "quote": quote,
    }


@router.post("/checkout/quote", status_code=status.HTTP_200_OK)
async def preview_checkout_quote(
    payload: CheckoutQuoteRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.calculate_quote(
        db=db,
        company_id=principal.company_id,
        user_id=principal.user.id,
        payload=payload,
    )


@router.post("/checkout/create-order", status_code=status.HTTP_201_CREATED)
async def create_cashfree_checkout_order(
    payload: CreateCheckoutOrderRequest,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.create_checkout_order(
        db=db,
        user=principal.user,
        company_id=principal.company_id,
        payload=payload,
    )


@router.get("/orders/{order_id}/verify", status_code=status.HTTP_200_OK)
async def verify_cashfree_order(
    order_id: str,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.verify_order_status(
        db=db,
        company_id=principal.company_id,
        order_id=order_id,
    )


@router.get("/history", status_code=status.HTTP_200_OK)
async def get_company_billing_history(
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    return await PlatformBillingService.list_company_history(db=db, company_id=principal.company_id)


@router.get("/invoices/{invoice_id}/download", status_code=status.HTTP_200_OK)
async def download_company_tax_invoice(
    invoice_id: UUID,
    principal: CompanyScopedPrincipal = Depends(require_company_permission(PermissionCode.COMPANY_PROFILE_READ)),
    db: AsyncSession = Depends(get_db),
):
    invoice = (
        await db.execute(
            select(BillingInvoice)
            .options(selectinload(BillingInvoice.payment).selectinload(BillingPayment.plan))
            .where(
                BillingInvoice.id == invoice_id,
                BillingInvoice.company_id == principal.company_id,
            )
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