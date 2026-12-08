"""Persist confirmed Google Calendar actions and event references.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "google_calendar_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_id", sa.Uuid(), nullable=False),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("scope", sa.String(length=16), server_default="occurrence", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("action_digest", sa.String(length=64), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result_event", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "operation IN ('create', 'reschedule', 'cancel')",
            name=op.f("ck_google_calendar_actions_operation"),
        ),
        sa.CheckConstraint(
            "scope IN ('occurrence', 'series')",
            name=op.f("ck_google_calendar_actions_scope"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'cancelled', 'expired', 'failed', 'stale', "
            "'outcome_unknown')",
            name=op.f("ck_google_calendar_actions_status"),
        ),
        sa.ForeignKeyConstraint(
            ["calendar_id"],
            ["google_calendars.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_actions_calendar_id_google_calendars"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_actions_family_id_families"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_actions_owner_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_google_calendar_actions")),
        sa.UniqueConstraint(
            "owner_id",
            "idempotency_key",
            name="uq_google_calendar_actions_owner_key",
        ),
    )
    op.create_index(
        op.f("ix_google_calendar_actions_calendar_id"),
        "google_calendar_actions",
        ["calendar_id"],
    )
    op.create_index(
        op.f("ix_google_calendar_actions_family_id"), "google_calendar_actions", ["family_id"]
    )
    op.create_index(
        op.f("ix_google_calendar_actions_owner_id"), "google_calendar_actions", ["owner_id"]
    )

    op.create_table(
        "google_calendar_event_refs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_id", sa.Uuid(), nullable=False),
        sa.Column("provider_event_id", sa.Text(), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("etag", sa.Text(), nullable=False),
        sa.Column("last_action_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "scope IN ('occurrence', 'series')", name=op.f("ck_google_calendar_event_refs_scope")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'cancelled')",
            name=op.f("ck_google_calendar_event_refs_status"),
        ),
        sa.ForeignKeyConstraint(
            ["calendar_id"],
            ["google_calendars.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_event_refs_calendar_id_google_calendars"),
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["google_connections.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_event_refs_connection_id_google_connections"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_event_refs_family_id_families"),
        ),
        sa.ForeignKeyConstraint(
            ["last_action_id"],
            ["google_calendar_actions.id"],
            ondelete="SET NULL",
            name=op.f("fk_google_calendar_event_refs_last_action_id_google_calendar_actions"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendar_event_refs_owner_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_google_calendar_event_refs")),
        sa.UniqueConstraint(
            "calendar_id",
            "provider_event_id",
            "scope",
            name="uq_google_calendar_event_ref",
        ),
    )
    for column in ("calendar_id", "connection_id", "family_id", "owner_id"):
        op.create_index(
            op.f(f"ix_google_calendar_event_refs_{column}"),
            "google_calendar_event_refs",
            [column],
        )


def downgrade() -> None:
    op.drop_table("google_calendar_event_refs")
    op.drop_table("google_calendar_actions")
