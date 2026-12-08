"""Persist scoped privacy export and deletion requests.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("UPDATE audit_events SET actor_label = actor_type, \"metadata\" = '{}'::jsonb")
    )
    op.create_table(
        "privacy_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="pending", nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("action_digest", sa.String(length=64), nullable=True),
        sa.Column(
            "pending_file_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "operation IN ('export', 'delete')", name=op.f("ck_privacy_requests_operation")
        ),
        sa.CheckConstraint("scope IN ('user', 'family')", name=op.f("ck_privacy_requests_scope")),
        sa.CheckConstraint(
            "status IN ('awaiting_confirmation', 'pending', 'processing', 'completed', "
            "'expired', 'failed')",
            name=op.f("ck_privacy_requests_status"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            ondelete="CASCADE",
            name=op.f("fk_privacy_requests_family_id_families"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name=op.f("fk_privacy_requests_owner_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_privacy_requests")),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_privacy_requests_owner_key"),
    )
    op.create_index(op.f("ix_privacy_requests_family_id"), "privacy_requests", ["family_id"])
    op.create_index(op.f("ix_privacy_requests_owner_id"), "privacy_requests", ["owner_id"])


def downgrade() -> None:
    op.drop_table("privacy_requests")
