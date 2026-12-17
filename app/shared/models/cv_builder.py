import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class CvPersonProfile(Base):
    """
    Separates the signed-in candidate's own CV profile (SELF) from each
    person the candidate helps (OTHER_PERSON). Copying a CV for the same
    person keeps this profile ID; starting a CV for a different person
    creates a new profile.
    """
    __tablename__ = "cv_person_profiles"
    __table_args__ = (
        Index("ix_cv_person_profiles_owner_scope", "owner_user_id", "profile_scope"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # SELF | OTHER_PERSON
    profile_scope: Mapped[str] = mapped_column(
        String(24), nullable=False, default="SELF", index=True
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False, default="My CV")
    # Required True for OTHER_PERSON before creating/exporting
    permission_confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    # Always True for SELF; set True atomically when 1 Works24 Coin unlocks OTHER_PERSON
    is_unlocked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    unlocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    documents: Mapped[list["CvDocument"]] = relationship(
        back_populates="person_profile",
        cascade="all, delete-orphan",
        order_by=lambda: CvDocument.updated_at.desc(),
    )


class CvDocument(Base):
    """
    Role-specific CV versions belonging to a CvPersonProfile.
    OTHER_PERSON documents stay strictly private (is_private=True) and are
    excluded from the creator's job applications and candidate matching.
    """
    __tablename__ = "cv_documents"
    __table_args__ = (
        Index("ix_cv_docs_owner_profile", "owner_user_id", "person_profile_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    person_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cv_person_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(160), nullable=False, default="Untitled CV"
    )
    # MANUAL | PROFILE | IMPORTED_CV
    source_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default="MANUAL"
    )
    template_key: Mapped[str] = mapped_column(
        String(48), nullable=False, default="ats_classic"
    )
    document_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    last_quality_score_100: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_quality_report_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    is_private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_exported_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    person_profile: Mapped["CvPersonProfile"] = relationship(back_populates="documents")


class CandidateCoinWallet(Base):
    """Stores purchased Works24 Coins (no expiry)."""
    __tablename__ = "candidate_coin_wallets"
    __table_args__ = (
        CheckConstraint("balance >= 0", name="ck_coin_wallet_non_negative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class CandidateCoinTransaction(Base):
    """Immutable coin ledger preventing duplicate credits or debits."""
    __tablename__ = "candidate_coin_transactions"
    __table_args__ = (
        Index("ix_coin_tx_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # CREDIT_PURCHASE | DEBIT_UNLOCK | ADMIN_ADJUST
    tx_type: Mapped[str] = mapped_column(String(32), nullable=False)
    coins_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    person_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cv_person_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    payment_order_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(
        String(160), unique=True, nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CvPersonUnlock(Base):
    """
    Hard database guarantee: at most one coin debit per buyer account
    and other person's profile ID.
    """
    __tablename__ = "cv_person_unlocks"
    __table_args__ = (
        UniqueConstraint(
            "buyer_user_id", "person_profile_id", name="uq_cv_unlock_buyer_person"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    buyer_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    person_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cv_person_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    coin_tx_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("candidate_coin_transactions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CoinPackOrder(Base):
    """Cashfree orders for Works24 Coin packs (SINGLE_1, FAMILY_5, BULK_10)."""
    __tablename__ = "coin_pack_orders"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pack_code: Mapped[str] = mapped_column(String(24), nullable=False)
    coins_count: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    cashfree_order_id: Mapped[str] = mapped_column(
        String(120), unique=True, nullable=False, index=True
    )
    cashfree_payment_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    payment_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # CREATED | PAID | FAILED
    payment_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="CREATED", index=True
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    gateway_payload_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    return_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cv_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    credited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )