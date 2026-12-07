from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ids import uuid7
from app.infrastructure.db import Base


class RecipeDraftRow(Base):
    __tablename__ = "recipe_drafts"
    __table_args__ = (
        CheckConstraint("visibility = 'private'", name="visibility"),
        CheckConstraint("status IN ('draft', 'not_saved', 'saved')", name="status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source_capture_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("captures.id", ondelete="SET NULL"), index=True
    )
    source_url: Mapped[str | None] = mapped_column(Text)
    normalized_draft: Mapped[dict[str, Any]] = mapped_column(JSONB)
    confirmed_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    visibility: Mapped[str] = mapped_column(String(16), server_default="private")
    status: Mapped[str] = mapped_column(String(16), server_default="draft")
    partner_recipe_id: Mapped[int | None] = mapped_column(Integer)
    partner_version: Mapped[int | None] = mapped_column(Integer)
    partner_canonical_url: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[UUID] = mapped_column(Uuid, unique=True, default=uuid7)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
