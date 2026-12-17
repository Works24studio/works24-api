import secrets
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.coins_governance.schemas import AdminCoinAdjustRequest
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.shared.models.cv_builder import (
    CandidateCoinTransaction,
    CandidateCoinWallet,
    CoinPackOrder,
    CvPersonUnlock,
)
from app.shared.models.user import User


class AdminCoinsGovernanceService:
    @staticmethod
    async def get_summary(db: AsyncSession) -> dict:
        paid_revenue = (
            await db.execute(
                select(func.coalesce(func.sum(CoinPackOrder.amount_inr), 0)).where(
                    CoinPackOrder.payment_status == "PAID"
                )
            )
        ).scalar_one()

        paid_orders_count = (
            await db.execute(
                select(func.count(CoinPackOrder.id)).where(
                    CoinPackOrder.payment_status == "PAID"
                )
            )
        ).scalar_one()

        total_sold = (
            await db.execute(
                select(
                    func.coalesce(func.sum(CandidateCoinTransaction.coins_delta), 0)
                ).where(CandidateCoinTransaction.tx_type == "CREDIT_PURCHASE")
            )
        ).scalar_one()

        total_spent_raw = (
            await db.execute(
                select(
                    func.coalesce(func.sum(CandidateCoinTransaction.coins_delta), 0)
                ).where(CandidateCoinTransaction.tx_type == "DEBIT_UNLOCK")
            )
        ).scalar_one()

        unlocked_profiles = (
            await db.execute(select(func.count(CvPersonUnlock.id)))
        ).scalar_one()

        active_wallets = (
            await db.execute(
                select(func.count(CandidateCoinWallet.user_id)).where(
                    CandidateCoinWallet.balance > 0
                )
            )
        ).scalar_one()

        return {
            "total_revenue_inr": float(paid_revenue),
            "total_coins_sold": int(total_sold),
            "total_coins_spent": abs(int(total_spent_raw)),
            "unlocked_other_profiles": int(unlocked_profiles),
            "active_wallets": int(active_wallets),
            "paid_orders_count": int(paid_orders_count),
        }

    @staticmethod
    async def list_orders(
        db: AsyncSession,
        status_filter: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        filters = []
        if status_filter:
            filters.append(CoinPackOrder.payment_status == status_filter.upper())
        if q and q.strip():
            term = f"%{q.strip()}%"
            filters.append(
                or_(
                    User.email.ilike(term),
                    CoinPackOrder.cashfree_order_id.ilike(term),
                    CoinPackOrder.pack_code.ilike(term),
                )
            )

        total = (
            await db.execute(
                select(func.count(CoinPackOrder.id))
                .join(User, User.id == CoinPackOrder.user_id)
                .where(*filters)
            )
        ).scalar_one()

        rows = (
            await db.execute(
                select(CoinPackOrder, User.email)
                .join(User, User.id == CoinPackOrder.user_id)
                .where(*filters)
                .order_by(CoinPackOrder.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "id": o.id,
                    "user_id": o.user_id,
                    "user_email": email,
                    "pack_code": o.pack_code,
                    "coins_count": o.coins_count,
                    "amount_inr": float(o.amount_inr),
                    "cashfree_order_id": o.cashfree_order_id,
                    "cashfree_payment_id": o.cashfree_payment_id,
                    "payment_status": o.payment_status,
                    "credited_at": o.credited_at,
                    "created_at": o.created_at,
                }
                for o, email in rows
            ],
        }

    @staticmethod
    async def list_wallets(
        db: AsyncSession, q: str | None = None, limit: int = 50, offset: int = 0
    ) -> dict:
        filters = []
        if q and q.strip():
            filters.append(User.email.ilike(f"%{q.strip()}%"))

        total = (
            await db.execute(
                select(func.count(CandidateCoinWallet.user_id))
                .join(User, User.id == CandidateCoinWallet.user_id)
                .where(*filters)
            )
        ).scalar_one()

        wallet_rows = (
            await db.execute(
                select(CandidateCoinWallet, User.email)
                .join(User, User.id == CandidateCoinWallet.user_id)
                .where(*filters)
                .order_by(CandidateCoinWallet.updated_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()

        tx_rows = (
            await db.execute(
                select(CandidateCoinTransaction, User.email)
                .join(User, User.id == CandidateCoinTransaction.user_id)
                .order_by(CandidateCoinTransaction.created_at.desc())
                .limit(50)
            )
        ).all()

        return {
            "total": total,
            "wallets": [
                {
                    "user_id": w.user_id,
                    "user_email": email,
                    "balance": w.balance,
                    "updated_at": w.updated_at,
                }
                for w, email in wallet_rows
            ],
            "recent_transactions": [
                {
                    "id": tx.id,
                    "user_id": tx.user_id,
                    "user_email": email,
                    "tx_type": tx.tx_type,
                    "coins_delta": tx.coins_delta,
                    "balance_after": tx.balance_after,
                    "payment_order_id": tx.payment_order_id,
                    "description": tx.description,
                    "created_at": tx.created_at,
                }
                for tx, email in tx_rows
            ],
        }

    @staticmethod
    async def adjust_wallet(
        db: AsyncSession,
        target_user_id: UUID,
        admin_user: User,
        payload: AdminCoinAdjustRequest,
    ) -> dict:
        if payload.coins_delta == 0:
            raise Works24Exception(
                message="Adjustment amount must be non-zero.",
                status_code=400,
                code="INVALID_ADJUSTMENT",
            )

        target_user = (
            await db.execute(select(User).where(User.id == target_user_id))
        ).scalar_one_or_none()
        if not target_user:
            raise ResourceNotFoundError("Candidate user not found.")

        wallet = (
            await db.execute(
                select(CandidateCoinWallet)
                .where(CandidateCoinWallet.user_id == target_user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not wallet:
            wallet = CandidateCoinWallet(user_id=target_user_id, balance=0)
            db.add(wallet)
            await db.flush()

        new_balance = wallet.balance + payload.coins_delta
        if new_balance < 0:
            raise Works24Exception(
                message=f"Cannot deduct {abs(payload.coins_delta)} coin(s). Current balance is {wallet.balance}.",
                status_code=400,
                code="NEGATIVE_BALANCE_NOT_ALLOWED",
            )

        wallet.balance = new_balance
        tx = CandidateCoinTransaction(
            user_id=target_user_id,
            tx_type="ADMIN_ADJUST",
            coins_delta=payload.coins_delta,
            balance_after=new_balance,
            idempotency_key=f"ADMIN_ADJ:{secrets.token_hex(8)}",
            description=f"Admin adjust: {payload.reason.strip()}"[:255],
        )
        db.add(tx)
        await db.flush()

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_COIN_ADJUST:{payload.coins_delta}:{target_user_id}",
            resource_type="CANDIDATE_COIN_WALLET",
            resource_id=str(target_user_id),
        )
        await db.commit()

        return {
            "user_id": target_user_id,
            "balance_after": new_balance,
            "coins_delta": payload.coins_delta,
            "transaction_id": tx.id,
        }