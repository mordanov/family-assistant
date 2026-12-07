"""Persist reminders, notification preferences, registrations and delivery history.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reminders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("recipient_type", sa.String(length=16), nullable=False),
        sa.Column("recipient_member_id", sa.Uuid(), nullable=True),
        sa.Column("recurrence_frequency", sa.String(length=16), nullable=True),
        sa.Column(
            "recurrence_weekdays",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("recurrence_time", sa.Time(), nullable=True),
        sa.Column("recurrence_start_date", sa.Date(), nullable=True),
        sa.Column("last_enqueued_occurrence_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_capture_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="scheduled", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'completed', 'dismissed', 'cancelled')",
            name=op.f("ck_reminders_status"),
        ),
        sa.CheckConstraint(
            "(recipient_type = 'family' AND recipient_member_id IS NULL) OR "
            "(recipient_type = 'member' AND recipient_member_id IS NOT NULL)",
            name=op.f("ck_reminders_recipient"),
        ),
        sa.CheckConstraint(
            "(recurrence_frequency IS NULL AND recurrence_time IS NULL "
            "AND recurrence_start_date IS NULL AND recurrence_weekdays = '[]'::jsonb) OR "
            "(recurrence_frequency = 'daily' AND recurrence_time IS NOT NULL "
            "AND recurrence_start_date IS NOT NULL AND recurrence_weekdays = '[]'::jsonb) OR "
            "(recurrence_frequency = 'weekly' AND recurrence_time IS NOT NULL "
            "AND recurrence_start_date IS NOT NULL "
            "AND jsonb_array_length(recurrence_weekdays) BETWEEN 1 AND 7)",
            name=op.f("ck_reminders_recurrence"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            name=op.f("fk_reminders_family_id_families"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_reminders_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recipient_member_id"],
            ["users.id"],
            name=op.f("fk_reminders_recipient_member_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_capture_id"],
            ["captures.id"],
            name=op.f("fk_reminders_source_capture_id_captures"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reminders")),
    )
    op.create_index(op.f("ix_reminders_family_id"), "reminders", ["family_id"])
    op.create_index(op.f("ix_reminders_owner_id"), "reminders", ["owner_id"])
    op.create_index(
        "ix_reminders_due",
        "reminders",
        ["status", "due_at"],
        postgresql_where=sa.text("status = 'scheduled'"),
    )

    op.create_table(
        "notification_preferences",
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("push_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("quiet_start", sa.Time(), nullable=True),
        sa.Column("quiet_end", sa.Time(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "(quiet_start IS NULL) = (quiet_end IS NULL)",
            name=op.f("ck_notification_preferences_quiet_hours"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            name=op.f("fk_notification_preferences_family_id_families"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["users.id"],
            name=op.f("fk_notification_preferences_member_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("member_id", name=op.f("pk_notification_preferences")),
    )
    op.create_index(
        op.f("ix_notification_preferences_family_id"), "notification_preferences", ["family_id"]
    )

    op.create_table(
        "push_registrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("permission", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="enabled", nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "permission IN ('granted', 'denied', 'unknown')",
            name=op.f("ck_push_registrations_permission"),
        ),
        sa.CheckConstraint(
            "status IN ('enabled', 'disabled')", name=op.f("ck_push_registrations_status")
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_push_registrations_device_id_devices"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            name=op.f("fk_push_registrations_family_id_families"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["users.id"],
            name=op.f("fk_push_registrations_member_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_push_registrations")),
        sa.UniqueConstraint("device_id", name=op.f("uq_push_registrations_device_id")),
        sa.UniqueConstraint("token", name=op.f("uq_push_registrations_token")),
    )
    op.create_index(op.f("ix_push_registrations_family_id"), "push_registrations", ["family_id"])
    op.create_index(op.f("ix_push_registrations_member_id"), "push_registrations", ["member_id"])

    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reminder_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_member_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=16), server_default="push", nullable=False),
        sa.Column("occurrence_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("provider_message_id", sa.String(length=200), nullable=True),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("channel IN ('push')", name=op.f("ck_notification_deliveries_channel")),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'suppressed', 'retrying', 'failed')",
            name=op.f("ck_notification_deliveries_status"),
        ),
        sa.ForeignKeyConstraint(
            ["recipient_member_id"],
            ["users.id"],
            name=op.f("fk_notification_deliveries_recipient_member_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reminder_id"],
            ["reminders.id"],
            name=op.f("fk_notification_deliveries_reminder_id_reminders"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
        sa.UniqueConstraint(
            "notification_id", name=op.f("uq_notification_deliveries_notification_id")
        ),
        sa.UniqueConstraint(
            "reminder_id",
            "recipient_member_id",
            "channel",
            "occurrence_at",
            name=op.f("uq_notification_deliveries_occurrence"),
        ),
    )
    op.create_index(
        op.f("ix_notification_deliveries_reminder_id"), "notification_deliveries", ["reminder_id"]
    )
    op.create_index(
        op.f("ix_notification_deliveries_recipient_member_id"),
        "notification_deliveries",
        ["recipient_member_id"],
    )

    op.create_table(
        "reminder_action_receipts",
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("reminder_id", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["users.id"],
            name=op.f("fk_reminder_action_receipts_member_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reminder_id"],
            ["reminders.id"],
            name=op.f("fk_reminder_action_receipts_reminder_id_reminders"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "member_id", "idempotency_key", name=op.f("pk_reminder_action_receipts")
        ),
    )
    op.create_index(
        op.f("ix_reminder_action_receipts_reminder_id"),
        "reminder_action_receipts",
        ["reminder_id"],
    )


def downgrade() -> None:
    op.drop_table("reminder_action_receipts", if_exists=True)
    op.drop_table("notification_deliveries")
    op.drop_table("push_registrations")
    op.drop_table("notification_preferences")
    op.drop_table("reminders")
