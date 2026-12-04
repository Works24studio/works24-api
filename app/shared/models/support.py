import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)  # e.g. TKT-2026-849201

    requester_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requester_persona: Mapped[str] = mapped_column(
        String(24), nullable=False, default="CANDIDATE"  # CANDIDATE | EMPLOYER | AGENCY
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )

    category: Mapped[str] = mapped_column(
        String(48),
        nullable=False,
        index=True,
        # ACCOUNT_AND_LOGIN | CV_AND_PROFILE_TOOLS | JOB_POSTING_AND_MODERATION |
        # APPLICATIONS_AND_ATS | VERIFICATION_AND_TRUST | BILLING_AND_PLANS | BUG_REPORT | OTHER
    )
    priority: Mapped[str] = mapped_column(
        String(16), nullable=False, default="MEDIUM", index=True  # LOW | MEDIUM | HIGH | URGENT
    )

    # Optional CRM 360° resource link (Job, Application, Company, CandidateProfile)
    related_resource_type: Mapped[str] = mapped_column(String(32), nullable=False, default="NONE")
    related_resource_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    subject: Mapped[str] = mapped_column(String(255), nullable=False)

    # OPEN | IN_PROGRESS | WAITING_ON_USER | RESOLVED | CLOSED
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN", index=True)

    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    csat_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1..5
    csat_feedback: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    requester: Mapped["User"] = relationship(foreign_keys=[requester_user_id])
    assignee: Mapped["User | None"] = relationship(foreign_keys=[assigned_to_user_id])
    company: Mapped["Company | None"] = relationship()
    messages: Mapped[list["SupportTicketMessage"]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="SupportTicketMessage.created_at.asc()",
    )


class SupportTicketMessage(Base):
    __tablename__ = "support_ticket_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sender_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sender_type: Mapped[str] = mapped_column(
        String(24), nullable=False  # USER | SUPPORT_STAFF | SYSTEM
    )
    is_internal_note: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    attachments_json: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    ticket: Mapped["SupportTicket"] = relationship(back_populates="messages")
    sender: Mapped["User | None"] = relationship()