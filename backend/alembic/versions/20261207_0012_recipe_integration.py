"""Persist private recipe drafts and Kitchen references.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recipe_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("source_capture_id", sa.Uuid(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "normalized_draft",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("confirmed_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("visibility", sa.String(length=16), server_default="private", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("partner_recipe_id", sa.Integer(), nullable=True),
        sa.Column("partner_version", sa.Integer(), nullable=True),
        sa.Column("partner_canonical_url", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("visibility = 'private'", name=op.f("ck_recipe_drafts_visibility")),
        sa.CheckConstraint(
            "status IN ('draft', 'not_saved', 'saved')", name=op.f("ck_recipe_drafts_status")
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            name=op.f("fk_recipe_drafts_family_id_families"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_recipe_drafts_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_capture_id"],
            ["captures.id"],
            name=op.f("fk_recipe_drafts_source_capture_id_captures"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipe_drafts")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_recipe_drafts_idempotency_key")),
    )
    op.create_index(op.f("ix_recipe_drafts_family_id"), "recipe_drafts", ["family_id"])
    op.create_index(op.f("ix_recipe_drafts_owner_id"), "recipe_drafts", ["owner_id"])
    op.create_index(
        op.f("ix_recipe_drafts_source_capture_id"), "recipe_drafts", ["source_capture_id"]
    )


def downgrade() -> None:
    op.drop_table("recipe_drafts")
