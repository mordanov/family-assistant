from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ids import uuid7
from app.infrastructure.db import Base


class GoogleOAuthFlowRow(Base):
    __tablename__ = "google_oauth_flows"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'redeemed', 'expired')",
            name="status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[UUID] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True
    )
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    callback_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    connection_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("google_connections.id", ondelete="SET NULL")
    )
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GoogleConnectionRow(Base):
    __tablename__ = "google_connections"
    __table_args__ = (
        CheckConstraint(
            "status IN ('connected', 'needs_reauth', "
            "'disconnected', 'error', 'revocation_pending')",
            name="status",
        ),
        UniqueConstraint(
            "owner_id", "provider_subject", name="uq_google_connections_owner_subject"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider_subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(320))
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text)
    granted_scopes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), server_default="connected")
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GoogleCalendarRow(Base):
    __tablename__ = "google_calendars"
    __table_args__ = (
        UniqueConstraint(
            "connection_id", "provider_calendar_id", name="uq_google_calendars_connection_remote"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    connection_id: Mapped[UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), index=True
    )
    provider_calendar_id: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(String(255))
    timezone: Mapped[str | None] = mapped_column(String(64))
    access_role: Mapped[str] = mapped_column(String(32))
    sharing_enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    actions_enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GoogleCalendarActionRow(Base):
    __tablename__ = "google_calendar_actions"
    __table_args__ = (
        CheckConstraint(
            "operation IN ('create', 'reschedule', 'cancel')",
            name="operation",
        ),
        CheckConstraint(
            "scope IN ('occurrence', 'series')",
            name="scope",
        ),
        CheckConstraint(
            "status IN ('pending', 'succeeded', 'cancelled', 'expired', 'failed', 'stale', "
            "'outcome_unknown')",
            name="status",
        ),
        UniqueConstraint(
            "owner_id", "idempotency_key", name="uq_google_calendar_actions_owner_key"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    calendar_id: Mapped[UUID] = mapped_column(
        ForeignKey("google_calendars.id", ondelete="CASCADE"), index=True
    )
    operation: Mapped[str] = mapped_column(String(16))
    scope: Mapped[str] = mapped_column(String(16), server_default="occurrence")
    status: Mapped[str] = mapped_column(String(24), server_default="pending")
    request_hash: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[UUID] = mapped_column(Uuid)
    action_digest: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    result_event: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GoogleCalendarEventRefRow(Base):
    __tablename__ = "google_calendar_event_refs"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'cancelled')", name="status"),
        CheckConstraint("scope IN ('occurrence', 'series')", name="scope"),
        UniqueConstraint(
            "calendar_id", "provider_event_id", "scope", name="uq_google_calendar_event_ref"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    connection_id: Mapped[UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), index=True
    )
    calendar_id: Mapped[UUID] = mapped_column(
        ForeignKey("google_calendars.id", ondelete="CASCADE"), index=True
    )
    provider_event_id: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    etag: Mapped[str] = mapped_column(Text)
    last_action_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("google_calendar_actions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
