from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

AnnouncementCategory = Literal[
    "NEW_FEATURE", "SYSTEM_UPDATE", "ANNOUNCEMENT", "MAINTENANCE", "PROMO"
]
AnnouncementSeverity = Literal["INFO", "SUCCESS", "WARNING", "URGENT"]
TargetAudience = Literal[
    "ALL", "CANDIDATES", "EMPLOYERS", "AGENCIES", "ADMINS", "GUESTS"
]


class AnnouncementCreateRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=180)
    message: str = Field(..., min_length=5, max_length=2000)
    category: AnnouncementCategory = "ANNOUNCEMENT"
    severity: AnnouncementSeverity = "INFO"
    target_audience: TargetAudience = "ALL"
    show_top_banner: bool = False
    cta_label: str | None = Field(default=None, max_length=60)
    action_url: str | None = Field(default=None, max_length=500)
    is_active: bool = True
    starts_at: datetime | None = None
    expires_at: datetime | None = None


class AnnouncementUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=180)
    message: str | None = Field(default=None, min_length=5, max_length=2000)
    category: AnnouncementCategory | None = None
    severity: AnnouncementSeverity | None = None
    target_audience: TargetAudience | None = None
    show_top_banner: bool | None = None
    cta_label: str | None = Field(default=None, max_length=60)
    action_url: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    starts_at: datetime | None = None
    expires_at: datetime | None = None