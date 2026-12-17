import json
from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.exceptions import PermissionDeniedError
from app.core.redis import cache_delete
from app.platform.modules.billing.cashfree_client import verify_cashfree_webhook_signature
from app.platform.modules.billing.service import PlatformBillingService
from app.shared.models.billing import BillingPayment
from app.shared.models.cv_builder import CoinPackOrder

router = APIRouter(prefix="/webhooks", tags=["Payment Webhooks"])


@router.post("/cashfree", status_code=status.HTTP_200_OK)
async def handle_cashfree_webhook(
    request: Request,
    x_webhook_signature: str | None = Header(default=None),
    x_webhook_timestamp: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    raw_body = await request.body()

    if not raw_body.strip():
        return {"received": True, "test": True}

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return {"received": True, "ignored": True}

    data = payload.get("data") or {}
    if payload.get("type") == "WEBHOOK" or "test_object" in data:
        return {"received": True, "test": True}

    if not verify_cashfree_webhook_signature(raw_body, x_webhook_timestamp, x_webhook_signature):
        raise PermissionDeniedError("Invalid Cashfree webhook signature.")

    event_type = str(payload.get("type") or "").upper()
    order = data.get("order") or {}
    payment_data = data.get("payment") or {}
    refund_data = data.get("refund") or {}
    order_id = str(order.get("order_id") or refund_data.get("order_id") or "")

    if not order_id:
        return {"received": True}

    # --- Route 1: Works24 Candidate Coin Pack Orders (COIN_*) ---
    if order_id.startswith("COIN_"):
        from app.platform.modules.coins.service import CoinsService

        if (
            event_type == "PAYMENT_SUCCESS_WEBHOOK"
            or str(payment_data.get("payment_status") or "").upper() == "SUCCESS"
        ):
            cf_payment_id = str(payment_data.get("cf_payment_id") or "")
            await CoinsService.finalize_paid_coin_order(
                db=db,
                cashfree_order_id=order_id,
                cashfree_payment_id=cf_payment_id or None,
                gateway_payload=payload,
            )
        elif event_type in ("PAYMENT_FAILED_WEBHOOK", "PAYMENT_USER_DROPPED_WEBHOOK"):
            coin_order = (
                await db.execute(
                    select(CoinPackOrder)
                    .where(CoinPackOrder.cashfree_order_id == order_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if coin_order and coin_order.payment_status == "CREATED":
                coin_order.payment_status = "FAILED"
                coin_order.failure_reason = str(
                    payment_data.get("payment_message") or event_type
                )[:255]
                coin_order.gateway_payload_json = payload
                await db.commit()
        return {"received": True, "order_id": order_id, "scope": "COINS"}

    # --- Route 2: Employer Billing & Subscription Orders ---
    if (
        event_type == "PAYMENT_SUCCESS_WEBHOOK"
        or str(payment_data.get("payment_status") or "").upper() == "SUCCESS"
    ):
        cf_payment_id = str(payment_data.get("cf_payment_id") or "")
        await PlatformBillingService.finalize_paid_order(
            db=db,
            cashfree_order_id=order_id,
            cashfree_payment_id=cf_payment_id or None,
            gateway_payload=payload,
        )

    elif event_type in ("PAYMENT_FAILED_WEBHOOK", "PAYMENT_USER_DROPPED_WEBHOOK"):
        payment = (
            await db.execute(
                select(BillingPayment)
                .where(BillingPayment.cashfree_order_id == order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if payment and payment.status == "CREATED":
            payment.status = "FAILED"
            payment.failure_reason = str(payment_data.get("payment_message") or event_type)[:255]
            payment.gateway_payload_json = payload
            await db.commit()

    elif event_type == "REFUND_STATUS_WEBHOOK":
        refund_status = str(refund_data.get("refund_status") or "").upper()
        payment = (
            await db.execute(
                select(BillingPayment)
                .options(selectinload(BillingPayment.invoice))
                .where(BillingPayment.cashfree_order_id == order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if payment:
            payment.gateway_payload_json = {
                **(payment.gateway_payload_json or {}),
                "refund_webhook": payload,
            }
            if refund_status == "SUCCESS":
                payment.status = "REFUNDED"
                if refund_data.get("refund_id"):
                    payment.refund_id = str(refund_data["refund_id"])[:64]
                if payment.invoice:
                    payment.invoice.status = "VOIDED_REFUNDED"
            await db.commit()
            await cache_delete(f"billing:entitlement:{payment.company_id}")

    return {"received": True, "order_id": order_id}