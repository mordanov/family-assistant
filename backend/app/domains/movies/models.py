from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ids import uuid7
from app.infrastructure.db import Base


class MovieActionRow(Base):
    __tablename__ = "movie_actions"
    __table_args__ = (
        CheckConstraint(
            "tmdb_type IN ('movie', 'tv')",
            name="tmdb_type",
        ),
        CheckConstraint(
            "category IN ('kids_series', 'adult_series', 'family_movie', 'adult_movie', 'cartoon')",
            name="category",
        ),
        CheckConstraint(
            "status IN ('pending', 'succeeded', 'cancelled', 'expired')",
            name="status",
        ),
        UniqueConstraint("owner_id", "idempotency_key", name="uq_movie_actions_owner_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer)
    tmdb_type: Mapped[str] = mapped_column(String(8))
    category: Mapped[str] = mapped_column(String(32))
    cartoon_subtype: Mapped[str | None] = mapped_column(String(32))
    request_hash: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[UUID] = mapped_column(Uuid)
    action_digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    result_media_id: Mapped[UUID | None] = mapped_column(Uuid)
    result_created: Mapped[bool | None]
    result_canonical_url: Mapped[str | None] = mapped_column(Text)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
