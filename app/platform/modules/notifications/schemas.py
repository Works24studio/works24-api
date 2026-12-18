from typing import Literal
from uuid import UUID
from pydantic import BaseModel


class MarkReadRequest(BaseModel):
    notification_id: UUID | None = None
    announcement_id: UUID | None = None
    dismiss_banner: bool = False
    mark_all: bool = False


class NotificationFeedItem(BaseModel):
    id: UUID
    source: Literal["NOTIFICATION", "ANNOUNCEMENT"]
    category: str
    severity: str
    title: str
    message: str
    cta_label: str | None = None
    action_url: str | None = None
    is_read: bool
    created_at: str