from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, field_validator

from app.platform.modules.support.constants import (
    RELATED_RESOURCE_TYPES,
    TICKET_CATEGORIES,
    TICKET_PRIORITIES,
)


class TicketAttachmentInput(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    url: str = Field(..., min_length=5, max_length=1000)


class SupportTicketCreateRequest(BaseModel):
    category: str
    subject: str = Field(..., min_length=5, max_length=255)
    message: str = Field(..., min_length=10, max_length=8000)
    priority: str = Field(default="MEDIUM")
    company_id: UUID | None = Field(
        default=None, description="Optional company workspace ID when raised by an Employer or Agency user."
    )
    related_resource_type: str = Field(default="NONE")
    related_resource_id: UUID | None = None
    attachments: list[TicketAttachmentInput] = Field(default_factory=list)

    @field_validator("category")
    @classmethod
    def check_category(cls, v: str) -> str:
        if v not in TICKET_CATEGORIES:
            raise ValueError(f"category must be one of {TICKET_CATEGORIES}")
        return v

    @field_validator("priority")
    @classmethod
    def check_priority(cls, v: str) -> str:
        if v not in TICKET_PRIORITIES:
            raise ValueError(f"priority must be one of {TICKET_PRIORITIES}")
        return v

    @field_validator("related_resource_type")
    @classmethod
    def check_resource_type(cls, v: str) -> str:
        if v not in RELATED_RESOURCE_TYPES:
            raise ValueError(f"related_resource_type must be one of {RELATED_RESOURCE_TYPES}")
        return v


class SupportTicketReplyRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=8000)
    attachments: list[TicketAttachmentInput] = Field(default_factory=list)


class SupportTicketCloseRequest(BaseModel):
    csat_rating: int | None = Field(default=None, ge=1, le=5)
    csat_feedback: str | None = Field(default=None, max_length=500)