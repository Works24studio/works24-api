import secrets
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.platform.modules.billing.cashfree_client import CashfreeClient
from app.platform.modules.notifications.service import NotificationService
from app.shared.models.cv_builder import (
    CandidateCoinTransaction,
    CandidateCoinWallet,
    CoinPackOrder,
)
from app.shared.models.user import User

COIN_PACKS: dict[str, dict] = {
    "SINGLE_1": {
        "pack_code": "SINGLE_1",
        "name": "Single CV",
        "coins": 1,
        "price_inr": Decimal("29.00"),
        "price_display": "₹29",
        "per_coin_inr": 29.0,
        "recommended": True,
    },
    "FAMILY_5": {
        "pack_code": "FAMILY_5",
        "name": "Family & Friends",
        "coins": 5,
        "price_inr": Decimal("99.00"),
        "price_display": "₹99",
        "per_coin_inr": 19.8,
        "recommended": False,
    },
    "BULK_10": {
        "pack_code": "BULK_10",
        "name": "Bulk Pack",
        "coins": 10,
        "price_inr": Decimal("149.00"),
        "price_display": "₹149",
        "per_coin_inr": 14.9,
        "recommended": False,
    },
}


class CoinsService:
    @staticmethod
    async def get_or_create_wallet(
        db: AsyncSession, user_id: UUID, for_update: bool = False
    ) -> CandidateCoinWallet:
        stmt = select(CandidateCoinWallet).where(CandidateCoinWallet.user_id == user_id)
        if for_update:
            stmt = stmt.with_for_update()
        wallet = (await db.execute(stmt)).scalar_one_or_none()
        if not wallet:
            wallet = CandidateCoinWallet(user_id=user_id, balance=0)
            db.add(wallet)
            await db.flush()
        return wallet

    @staticmethod
    async def list_packs(db: AsyncSession, user: User) -> dict:
        wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
        balance = wallet.balance
        await db.commit()
        return {
            "balance": balance,
            "packs": [
                {
                    **p,
                    "price_inr": float(p["price_inr"]),
                }
                for p in COIN_PACKS.values()
            ],
        }

    @staticmethod
    async def get_history(
        db: AsyncSession, user: User, limit: int = 50, offset: int = 0
    ) -> dict:
        wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
        total = (
            await db.execute(
                select(func.count(CandidateCoinTransaction.id)).where(
                    CandidateCoinTransaction.user_id == user.id
                )
            )
        ).scalar_one()
        rows = (
            await db.execute(
                select(CandidateCoinTransaction)
                .where(CandidateCoinTransaction.user_id == user.id)
                .order_by(CandidateCoinTransaction.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        balance = wallet.balance
        await db.commit()
        return {
            "balance": balance,
            "total": total,
            "items": [
                {
                    "id": r.id,
                    "tx_type": r.tx_type,
                    "coins_delta": r.coins_delta,
                    "balance_after": r.balance_after,
                    "person_profile_id": r.person_profile_id,
                    "payment_order_id": r.payment_order_id,
                    "description": r.description,
                    "created_at": r.created_at,
                }
                for r in rows
            ],
        }

    @staticmethod
    async def create_order(
        db: AsyncSession,
        user: User,
        pack_code: str,
        return_document_id: UUID | None = None,
    ) -> dict:
        code = pack_code.strip().upper()
        pack = COIN_PACKS.get(code)
        if not pack:
            raise Works24Exception(
                message="Invalid coin pack selected. Choose SINGLE_1, FAMILY_5, or BULK_10.",
                status_code=400,
                code="INVALID_COIN_PACK",
            )

        now = datetime.now(timezone.utc)
        cashfree_order_id = f"COIN_{now.year}_{secrets.token_hex(6).upper()}"

        order = CoinPackOrder(
            user_id=user.id,
            pack_code=code,
            coins_count=pack["coins"],
            amount_inr=pack["price_inr"],
            cashfree_order_id=cashfree_order_id,
            payment_status="CREATED",
            return_document_id=return_document_id,
        )
        db.add(order)
        await db.flush()

        base_portal = (settings.EMPLOYER_PORTAL_URL or "https://works24.in").rstrip("/")
        return_url = (
            f"{base_portal}/candidate/cv-builder?coin_order_id={cashfree_order_id}"
        )
        if return_document_id:
            return_url += f"&doc_id={return_document_id}"

        api_base = (
            getattr(settings, "API_PUBLIC_BASE_URL", None)
            or "https://works24-api.onrender.com"
        ).rstrip("/")
        notify_url = f"{api_base}{settings.API_V1_PREFIX}/webhooks/cashfree"

        cf_order = await CashfreeClient.create_order(
            order_id=cashfree_order_id,
            order_amount=pack["price_inr"],
            customer_id=str(user.id),
            customer_name=getattr(user, "full_name", None) or "Works24 Candidate",
            customer_email=user.email,
            customer_phone=getattr(user, "phone", None) or "9999999999",
            return_url=return_url,
            notify_url=notify_url,
            order_note=f"Works24 Coins - {pack['name']} ({pack['coins']} coin(s))",
        )

        order.payment_session_id = cf_order.get("payment_session_id")
        order.gateway_payload_json = cf_order

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action=f"COIN_ORDER_CREATED:{code}",
            resource_type="COIN_PACK_ORDER",
            resource_id=str(order.id),
        )
        await db.commit()

        return {
            "order_id": str(order.id),
            "cashfree_order_id": cashfree_order_id,
            "payment_session_id": order.payment_session_id,
            "cashfree_env": (settings.CASHFREE_ENV or "PRODUCTION").upper(),
            "pack_code": code,
            "coins_count": pack["coins"],
            "amount_inr": float(pack["price_inr"]),
            "return_document_id": str(return_document_id) if return_document_id else None,
        }

    @staticmethod
    async def finalize_paid_coin_order(
        db: AsyncSession,
        cashfree_order_id: str,
        cashfree_payment_id: str | None = None,
        gateway_payload: dict | None = None,
    ) -> CoinPackOrder:
        """
        Idempotent coin credit: repeated payment confirmations credit the pack strictly once.
        """
        order = (
            await db.execute(
                select(CoinPackOrder)
                .where(CoinPackOrder.cashfree_order_id == cashfree_order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()

        if not order:
            raise ResourceNotFoundError(f"Coin order {cashfree_order_id} not found.")

        if order.payment_status == "PAID" and order.credited_at is not None:
            return order

        idempotency_key = f"CREDIT:{cashfree_order_id}"
        existing_tx = (
            await db.execute(
                select(CandidateCoinTransaction.id).where(
                    CandidateCoinTransaction.idempotency_key == idempotency_key
                )
            )
        ).scalar_one_or_none()

        now = datetime.now(timezone.utc)
        order.payment_status = "PAID"
        order.cashfree_payment_id = cashfree_payment_id or order.cashfree_payment_id
        order.credited_at = order.credited_at or now
        if gateway_payload:
            order.gateway_payload_json = gateway_payload

        if not existing_tx:
            wallet = await CoinsService.get_or_create_wallet(
                db, order.user_id, for_update=True
            )
            wallet.balance += order.coins_count
            pack_meta = COIN_PACKS.get(order.pack_code, {})
            pack_name = pack_meta.get("name", order.pack_code)
            db.add(
                CandidateCoinTransaction(
                    user_id=order.user_id,
                    tx_type="CREDIT_PURCHASE",
                    coins_delta=order.coins_count,
                    balance_after=wallet.balance,
                    payment_order_id=cashfree_order_id,
                    idempotency_key=idempotency_key,
                    description=f"Purchased {pack_name} ({order.coins_count} coin(s))",
                )
            )

            await NotificationService.emit(
                db,
                user_id=order.user_id,
                category="BILLING",
                severity="SUCCESS",
                title=f"{order.coins_count} Works24 Coin(s) Credited",
                message=f"Your coin pack purchase ({pack_name}) is complete. Ready to use in Design Your CV.",
                action_url="/candidate/cv-builder",
            )

        await log_audit_event(
            db=db,
            actor_user_id=order.user_id,
            action=f"COIN_ORDER_PAID:{order.pack_code}",
            resource_type="COIN_PACK_ORDER",
            resource_id=str(order.id),
        )
        await db.commit()
        return order

    @staticmethod
    async def verify_order(db: AsyncSession, user: User, cashfree_order_id: str) -> dict:
        order = (
            await db.execute(
                select(CoinPackOrder).where(
                    CoinPackOrder.cashfree_order_id == cashfree_order_id,
                    CoinPackOrder.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if not order:
            raise ResourceNotFoundError("Coin order not found.")

        if order.payment_status == "PAID":
            wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
            balance = wallet.balance
            return {
                "status": "PAID",
                "cashfree_order_id": cashfree_order_id,
                "coins_credited": order.coins_count,
                "balance": balance,
                "return_document_id": (
                    str(order.return_document_id) if order.return_document_id else None
                ),
            }

        cf_order, cf_payments = await CashfreeClient.fetch_order_payments(cashfree_order_id)
        order_status = str(cf_order.get("order_status") or "").upper()
        success_txn = next(
            (p for p in cf_payments if str(p.get("payment_status") or "").upper() == "SUCCESS"),
            None,
        )

        if order_status == "PAID" or success_txn:
            cf_pay_id = str(success_txn.get("cf_payment_id")) if success_txn else None
            settled = await CoinsService.finalize_paid_coin_order(
                db=db,
                cashfree_order_id=cashfree_order_id,
                cashfree_payment_id=cf_pay_id,
                gateway_payload={"order": cf_order, "payments": cf_payments},
            )
            wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
            return {
                "status": "PAID",
                "cashfree_order_id": cashfree_order_id,
                "coins_credited": settled.coins_count,
                "balance": wallet.balance,
                "return_document_id": (
                    str(settled.return_document_id) if settled.return_document_id else None
                ),
            }

        wallet = await CoinsService.get_or_create_wallet(db, user.id, for_update=False)
        return {
            "status": order.payment_status,
            "cashfree_order_id": cashfree_order_id,
            "coins_credited": 0,
            "balance": wallet.balance,
            "return_document_id": (
                str(order.return_document_id) if order.return_document_id else None
            ),
        }