"""Persist owner-bound Movie Catalog confirmations and references.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "movie_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("tmdb_type", sa.String(length=8), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("cartoon_subtype", sa.String(length=32), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("action_digest", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("result_media_id", sa.Uuid(), nullable=True),
        sa.Column("result_created", sa.Boolean(), nullable=True),
        sa.Column("result_canonical_url", sa.Text(), nullable=True),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("tmdb_type IN ('movie', 'tv')", name=op.f("ck_movie_actions_tmdb_type")),
        sa.CheckConstraint(
            "category IN ('kids_series', 'adult_series', 'family_movie', 'adult_movie', 'cartoon')",
            name=op.f("ck_movie_actions_category"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'cancelled', 'expired')",
            name=op.f("ck_movie_actions_status"),
        ),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            ondelete="CASCADE",
            name=op.f("fk_movie_actions_family_id_families"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name=op.f("fk_movie_actions_owner_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_movie_actions")),
        sa.UniqueConstraint("owner_id", "idempotency_key", name=op.f("uq_movie_actions_owner_id")),
    )
    op.create_index(op.f("ix_movie_actions_family_id"), "movie_actions", ["family_id"])
    op.create_index(op.f("ix_movie_actions_owner_id"), "movie_actions", ["owner_id"])


def downgrade() -> None:
    op.drop_table("movie_actions")
