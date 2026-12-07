from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.api.v1.schemas.assistant import CaptureSource, CaptureStatus, InteractionStatus
from app.api.v1.schemas.common import Visibility
from app.core.clock import utcnow
from app.core.ids import uuid7
from app.infrastructure.db import Base


class ConversationRow(Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("family_id", "owner_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(ForeignKey("families.id"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CaptureRow(Base):
    __tablename__ = "captures"
    __table_args__ = (
        UniqueConstraint("family_id", "created_by", "idempotency_key"),
        CheckConstraint("visibility IN ('family', 'private')", name="visibility"),
        CheckConstraint(
            "status IN ('received', 'processing', 'processed', 'needs_review', 'failed')",
            name="status",
        ),
        Index("ix_captures_family_id_id", "family_id", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(ForeignKey("families.id"))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"))
    source: Mapped[CaptureSource] = mapped_column(String(16))
    text: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[Visibility] = mapped_column(String(8))
    status: Mapped[CaptureStatus] = mapped_column(String(16))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    failure_retryable: Mapped[bool] = mapped_column(default=False)
    idempotency_key: Mapped[UUID]
    request_hash: Mapped[str] = mapped_column(String(64))
    client_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CaptureAttachment(Base):
    __tablename__ = "capture_attachments"
    __table_args__ = (UniqueConstraint("capture_id", "position"),)

    attachment_id: Mapped[UUID] = mapped_column(ForeignKey("attachments.id"), primary_key=True)
    capture_id: Mapped[UUID] = mapped_column(ForeignKey("captures.id", ondelete="CASCADE"))
    position: Mapped[int]


class ProcessingRun(Base):
    __tablename__ = "capture_processing_runs"
    __table_args__ = (
        UniqueConstraint("capture_id", "number", name="uq_capture_processing_runs_number"),
        UniqueConstraint(
            "capture_id", "idempotency_key", name="uq_capture_processing_runs_idempotency"
        ),
        CheckConstraint(
            "status IN ('received', 'processing', 'processed', 'needs_review', 'failed')",
            name="status",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    capture_id: Mapped[UUID] = mapped_column(ForeignKey("captures.id", ondelete="CASCADE"))
    number: Mapped[int]
    version: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[UUID]
    status: Mapped[CaptureStatus] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Interpretation(Base):
    __tablename__ = "capture_interpretations"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("capture_processing_runs.id", ondelete="CASCADE"), primary_key=True
    )
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq"),
        Index(
            "uq_conversation_messages_capture_user",
            "capture_id",
            unique=True,
            postgresql_where=text("role = 'user'"),
        ),
        Index("ix_conversation_messages_capture_id", "capture_id"),
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    capture_id: Mapped[UUID] = mapped_column(ForeignKey("captures.id", ondelete="CASCADE"))
    seq: Mapped[int]
    role: Mapped[str] = mapped_column(String(9))
    text: Mapped[str | None] = mapped_column(Text)
    supersedes_seq: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PendingInteraction(Base):
    __tablename__ = "pending_interactions"
    __table_args__ = (
        CheckConstraint("type IN ('clarification', 'choice', 'confirmation')", name="type"),
        CheckConstraint("status IN ('pending', 'resolved', 'cancelled')", name="status"),
        CheckConstraint("(type = 'confirmation') = (action_snapshot IS NOT NULL)", name="action"),
        Index("ix_pending_interactions_conversation_id_id", "conversation_id", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversation_messages.id", ondelete="CASCADE"), unique=True
    )
    response_capture_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("captures.id", ondelete="SET NULL"), unique=True
    )
    type: Mapped[str] = mapped_column(String(16))
    status: Mapped[InteractionStatus] = mapped_column(String(10))
    prompt: Mapped[str] = mapped_column(Text)
    options: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    resolution: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    resolution_key: Mapped[UUID | None]
    resolution_hash: Mapped[str | None] = mapped_column(String(64))
    action_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
