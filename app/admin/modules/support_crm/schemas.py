from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, field_validator

from app.platform.modules.support.constants import TICKET_PRIORITIES
from app.platform.modules.support.schemas import TicketAttachmentInput


class AdminTicketAssignRequest(BaseModel):
    assigned_to_user_id: UUID | None = Field(
        default=None,
        description="Staff user ID to assign. Leave null if setting priority only, or pass own ID to claim.",
    )
    priority: str | None = Field(default=None, description="Optional priority escalation: LOW | MEDIUM | HIGH | URGENT")

    @field_validator("priority")
    @classmethod
    def check_priority(cls, v: str | None) -> str | None:
        if v is not None and v not in TICKET_PRIORITIES:
            raise ValueError(f"priority must be one of {TICKET_PRIORITIES}")
        return v


class AdminTicketMessageRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=8000)
    is_internal_note: bool = Field(
        default=False,
        description="True = Private staff collaboration note (hidden from user, no email). False = Public reply to user.",
    )
    mark_resolved: bool = Field(
        default=False,
        description="When sending a public reply, optionally mark the ticket RESOLVED immediately.",
    )
    attachments: list[TicketAttachmentInput] = Field(default_factory=list)


class AdminTicketStatusRequest(BaseModel):
    status: Literal["OPEN", "IN_PROGRESS", "WAITING_ON_USER", "RESOLVED", "CLOSED"]
    internal_reason: str | None = Field(default=None, max_length=500)