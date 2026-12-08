"""Persist user-bound Google OAuth connections and calendar permissions.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "google_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("provider_subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
        sa.Column("granted_scopes", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="connected", nullable=False),
        sa.Column(
            "connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('connected', 'needs_reauth', 'disconnected', 'error', "
            "'revocation_pending')",
            name=op.f("ck_google_connections_status"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_connections_family_id_families"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_connections_owner_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_google_connections")),
        sa.UniqueConstraint(
            "owner_id",
            "provider_subject",
            name="uq_google_connections_owner_subject",
        ),
    )
    op.create_index(op.f("ix_google_connections_family_id"), "google_connections", ["family_id"])
    op.create_index(op.f("ix_google_connections_owner_id"), "google_connections", ["owner_id"])

    op.create_table(
        "google_calendars",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("provider_calendar_id", sa.Text(), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=True),
        sa.Column("access_role", sa.String(length=32), nullable=False),
        sa.Column("sharing_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("actions_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["google_connections.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_calendars_connection_id_google_connections"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_google_calendars")),
        sa.UniqueConstraint(
            "connection_id",
            "provider_calendar_id",
            name="uq_google_calendars_connection_remote",
        ),
    )
    op.create_index(
        op.f("ix_google_calendars_connection_id"), "google_calendars", ["connection_id"]
    )

    op.create_table(
        "google_oauth_flows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("callback_code_hash", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'redeemed', 'expired')",
            name=op.f("ck_google_oauth_flows_status"),
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["google_connections.id"],
            ondelete="SET NULL",
            name=op.f("fk_google_oauth_flows_connection_id_google_connections"),
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_oauth_flows_device_id_devices"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_oauth_flows_family_id_families"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name=op.f("fk_google_oauth_flows_owner_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_google_oauth_flows")),
        sa.UniqueConstraint("state_hash", name=op.f("uq_google_oauth_flows_state_hash")),
        sa.UniqueConstraint(
            "callback_code_hash", name=op.f("uq_google_oauth_flows_callback_code_hash")
        ),
    )
    op.create_index(op.f("ix_google_oauth_flows_device_id"), "google_oauth_flows", ["device_id"])
    op.create_index(op.f("ix_google_oauth_flows_family_id"), "google_oauth_flows", ["family_id"])
    op.create_index(op.f("ix_google_oauth_flows_owner_id"), "google_oauth_flows", ["owner_id"])


def downgrade() -> None:
    op.drop_table("google_oauth_flows")
    op.drop_table("google_calendars")
    op.drop_table("google_connections")
