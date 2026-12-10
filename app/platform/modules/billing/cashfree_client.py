import base64
import hashlib
import hmac
import re
from decimal import Decimal
import httpx
from app.core.config import settings
from app.core.exceptions import Works24Exception


def _get_cashfree_base_url() -> str:
    env = (settings.CASHFREE_ENV or "PRODUCTION").strip().upper()
    if env == "SANDBOX":
        return "https://sandbox.cashfree.com/pg"
    return "https://api.cashfree.com/pg"


def _sanitize_indian_phone(raw_phone: str | None) -> str:
    """Cashfree Production requires a clean 10-digit Indian mobile number."""
    digits = re.sub(r"\D", "", raw_phone or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return digits
    return "9999999999"


def _cashfree_headers() -> dict[str, str]:
    if not settings.CASHFREE_CLIENT_ID or not settings.CASHFREE_CLIENT_SECRET:
        raise Works24Exception(
            message="Cashfree Payment Gateway credentials are not configured on the server.",
            status_code=503,
            code="PAYMENT_GATEWAY_NOT_CONFIGURED",
        )
    return {
        "Content-Type": "application/json",
        "x-api-version": settings.CASHFREE_API_VERSION,
        "x-client-id": settings.CASHFREE_CLIENT_ID,
        "x-client-secret": settings.CASHFREE_CLIENT_SECRET,
    }


def verify_cashfree_webhook_signature(
    raw_body: bytes,
    timestamp: str | None,
    signature: str | None,
) -> bool:
    secret = settings.CASHFREE_WEBHOOK_SECRET or settings.CASHFREE_CLIENT_SECRET
    if not secret or not timestamp or not signature:
        return False
    signed_payload = timestamp.encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).digest()
    expected_sig = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected_sig, signature.strip())


class CashfreeClient:
    @staticmethod
    async def create_order(
        *,
        order_id: str,
        order_amount: Decimal,
        customer_id: str,
        customer_name: str,
        customer_email: str,
        customer_phone: str | None,
        return_url: str,
        notify_url: str,
        order_note: str,
    ) -> dict:
        payload = {
            "order_id": order_id,
            "order_amount": float(order_amount),
            "order_currency": "INR",
            "customer_details": {
                "customer_id": customer_id,
                "customer_name": (customer_name or "Works24 Customer").strip()[:100],
                "customer_email": customer_email.strip().lower(),
                "customer_phone": _sanitize_indian_phone(customer_phone),
            },
            "order_meta": {
                "return_url": return_url,
                "notify_url": notify_url,
            },
            "order_note": order_note[:240],
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{_get_cashfree_base_url()}/orders",
                json=payload,
                headers=_cashfree_headers(),
            )
            if resp.status_code not in (200, 201):
                detail = resp.text[:300]
                raise Works24Exception(
                    message=f"Could not initiate Cashfree payment order ({resp.status_code}): {detail}",
                    status_code=502,
                    code="CASHFREE_ORDER_FAILED",
                )
            return resp.json()

    @staticmethod
    async def fetch_order_payments(order_id: str) -> tuple[dict, list[dict]]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            order_resp = await client.get(
                f"{_get_cashfree_base_url()}/orders/{order_id}",
                headers=_cashfree_headers(),
            )
            if order_resp.status_code != 200:
                raise Works24Exception(
                    message="Unable to verify order status with Cashfree.",
                    status_code=502,
                    code="CASHFREE_VERIFY_FAILED",
                )
            pay_resp = await client.get(
                f"{_get_cashfree_base_url()}/orders/{order_id}/payments",
                headers=_cashfree_headers(),
            )
            payments = pay_resp.json() if pay_resp.status_code == 200 else []
            return order_resp.json(), payments if isinstance(payments, list) else []

    @staticmethod
    async def create_refund(
        *,
        order_id: str,
        refund_id: str,
        refund_amount: Decimal,
        refund_note: str,
    ) -> dict:
        payload = {
            "refund_amount": float(refund_amount),
            "refund_id": refund_id,
            "refund_note": refund_note[:240],
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{_get_cashfree_base_url()}/orders/{order_id}/refunds",
                json=payload,
                headers=_cashfree_headers(),
            )
            if resp.status_code not in (200, 201):
                raise Works24Exception(
                    message=f"Cashfree refund initiation failed: {resp.text[:250]}",
                    status_code=502,
                    code="CASHFREE_REFUND_FAILED",
                )
            return resp.json()