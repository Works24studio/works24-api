import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class CandidateCvAnalysis(Base):
    __tablename__ = "candidate_cv_analyses"
    __table_args__ = (
        Index("ix_cv_analyses_profile_sha", "candidate_profile_id", "cv_sha256"),
        Index("ix_cv_analyses_readable_analyzed", "is_readable", "analyzed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )

    cv_public_id: Mapped[str] = mapped_column(String(255), nullable=False)
    cv_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)
    is_readable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Cached extraction output (reused across Works24 Pulse Quality, Sync & Admin 360°)
    raw_text_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    parsed_cv_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    # CV Quality Score (0.0 to 10.0) & Full Pulse Report
    quality_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    quality_report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    # 100-Point CV-Profile Sync Diff (populated by Sync Engine)
    sync_report_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    profile: Mapped["CandidateProfile"] = relationship(back_populates="cv_analysis")