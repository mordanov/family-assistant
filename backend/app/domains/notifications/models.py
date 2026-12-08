from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ids import uuid7
from app.infrastructure.db import Base


class ReminderRow(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'completed', 'dismissed', 'cancelled')", name="status"
        ),
        CheckConstraint(
            "(recipient_type = 'family' AND recipient_member_id IS NULL) OR "
            "(recipient_type = 'member' AND recipient_member_id IS NOT NULL)",
            name="recipient",
        ),
        CheckConstraint(
            "(recurrence_frequency IS NULL AND recurrence_time IS NULL "
            "AND recurrence_start_date IS NULL AND recurrence_weekdays = '[]'::jsonb) OR "
            "(recurrence_frequency = 'daily' AND recurrence_time IS NOT NULL "
            "AND recurrence_start_date IS NOT NULL AND recurrence_weekdays = '[]'::jsonb) OR "
            "(recurrence_frequency = 'weekly' AND recurrence_time IS NOT NULL "
            "AND recurrence_start_date IS NOT NULL "
            "AND jsonb_array_length(recurrence_weekdays) BETWEEN 1 AND 7)",
            name="recurrence",
        ),
        Index(
            "ix_reminders_due", "status", "due_at", postgresql_where=text("status = 'scheduled'")
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64))
    recipient_type: Mapped[str] = mapped_column(String(16))
    recipient_member_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    recurrence_frequency: Mapped[str | None] = mapped_column(String(16))
    recurrence_weekdays: Mapped[list[int]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    recurrence_time: Mapped[time | None] = mapped_column(Time)
    recurrence_start_date: Mapped[date | None] = mapped_column(Date)
    last_enqueued_occurrence_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_capture_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("captures.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(16), server_default="scheduled")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationPreferenceRow(Base):
    __tablename__ = "notification_preferences"
    __table_args__ = (
        CheckConstraint("(quiet_start IS NULL) = (quiet_end IS NULL)", name="quiet_hours"),
    )

    member_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    push_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    timezone: Mapped[str] = mapped_column(String(64))
    quiet_start: Mapped[time | None] = mapped_column(Time)
    quiet_end: Mapped[time | None] = mapped_column(Time)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PushRegistrationRow(Base):
    __tablename__ = "push_registrations"
    __table_args__ = (
        CheckConstraint("permission IN ('granted', 'denied', 'unknown')", name="permission"),
        CheckConstraint("status IN ('enabled', 'disabled')", name="status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(
        ForeignKey("families.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[UUID] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), unique=True
    )
    token: Mapped[str | None] = mapped_column(Text, unique=True)
    permission: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default="enabled")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationDeliveryRow(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        CheckConstraint("channel IN ('push')", name="channel"),
        CheckConstraint(
            "status IN ('pending', 'sent', 'suppressed', 'retrying', 'failed')", name="status"
        ),
        UniqueConstraint(
            "reminder_id",
            "recipient_member_id",
            "channel",
            "occurrence_at",
            name="uq_notification_deliveries_occurrence",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    reminder_id: Mapped[UUID] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), index=True
    )
    recipient_member_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(16), server_default="push")
    occurrence_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notification_id: Mapped[UUID] = mapped_column(Uuid, default=uuid7, unique=True)
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReminderActionReceiptRow(Base):
    __tablename__ = "reminder_action_receipts"

    member_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    idempotency_key: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    reminder_id: Mapped[UUID] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), index=True
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
