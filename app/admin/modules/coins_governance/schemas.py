from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, Field


class AdminCoinsSummaryResponse(BaseModel):
    total_revenue_inr: float
    total_coins_sold: int
    total_coins_spent: int
    unlocked_other_profiles: int
    active_wallets: int
    paid_orders_count: int


class AdminCoinOrderItem(BaseModel):
    id: UUID
    user_id: UUID
    user_email: str
    pack_code: str
    coins_count: int
    amount_inr: float
    cashfree_order_id: str
    cashfree_payment_id: str | None = None
    payment_status: str
    credited_at: datetime | None = None
    created_at: datetime


class AdminCoinOrdersListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AdminCoinOrderItem]


class AdminCoinWalletItem(BaseModel):
    user_id: UUID
    user_email: str
    balance: int
    updated_at: datetime


class AdminCoinTransactionItem(BaseModel):
    id: UUID
    user_id: UUID
    user_email: str
    tx_type: str
    coins_delta: int
    balance_after: int
    payment_order_id: str | None = None
    description: str
    created_at: datetime


class AdminCoinWalletsResponse(BaseModel):
    total: int
    wallets: list[AdminCoinWalletItem]
    recent_transactions: list[AdminCoinTransactionItem]


class AdminCoinAdjustRequest(BaseModel):
    coins_delta: int = Field(..., description="Positive to credit, negative to deduct")
    reason: str = Field(..., min_length=5, max_length=250)


class AdminCoinAdjustResponse(BaseModel):
    user_id: UUID
    balance_after: int
    coins_delta: int
    transaction_id: UUID