from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, Field


class CoinPackItem(BaseModel):
    pack_code: str
    name: str
    coins: int
    price_inr: float
    price_display: str
    per_coin_inr: float
    recommended: bool = False


class CoinPacksResponse(BaseModel):
    balance: int
    packs: list[CoinPackItem]


class CreateCoinOrderRequest(BaseModel):
    pack_code: str = Field(..., description="SINGLE_1 | FAMILY_5 | BULK_10")
    return_document_id: UUID | None = Field(
        default=None,
        description="Optional CV document ID to return the candidate to after payment",
    )


class CreateCoinOrderResponse(BaseModel):
    order_id: str
    cashfree_order_id: str
    payment_session_id: str | None
    cashfree_env: str
    pack_code: str
    coins_count: int
    amount_inr: float
    return_document_id: str | None = None


class VerifyCoinOrderResponse(BaseModel):
    status: str
    cashfree_order_id: str
    coins_credited: int
    balance: int
    return_document_id: str | None = None


class CoinTransactionItem(BaseModel):
    id: UUID
    tx_type: str
    coins_delta: int
    balance_after: int
    person_profile_id: UUID | None = None
    payment_order_id: str | None = None
    description: str
    created_at: datetime


class CoinHistoryResponse(BaseModel):
    balance: int
    total: int
    items: list[CoinTransactionItem]