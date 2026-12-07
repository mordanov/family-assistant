"""Add versioned capture embeddings for optional semantic search."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None
EMBEDDING_DIMENSIONS = 1536


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "capture_embeddings",
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("model", sa.String(64), primary_key=True, nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"dimensions = {EMBEDDING_DIMENSIONS}", name="dimensions"),
    )
    op.create_index(
        "ix_capture_embeddings_embedding",
        "capture_embeddings",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_table(
        "capture_topics",
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("label", sa.String(64), primary_key=True, nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "capture_relationships",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("families.id"), nullable=False),
        sa.Column(
            "source_capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_seq", sa.Integer(), nullable=False),
        sa.Column("target_seq", sa.Integer(), nullable=False),
        sa.Column("relation_type", sa.String(32), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("provenance", sa.String(20), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "source_capture_id",
            "target_capture_id",
            "relation_type",
            name="uq_capture_relationships_identity",
        ),
        sa.CheckConstraint(
            "relation_type IN ('related_to', 'part_of', 'follows')", name="relation_type"
        ),
        sa.CheckConstraint("target_seq < source_seq", name="sequence_order"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence"),
        sa.CheckConstraint("provenance IN ('ai_inferred', 'user_stated')", name="provenance"),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'expired')", name="status"
        ),
    )
    op.create_index(
        "ix_capture_relationships_family_status",
        "capture_relationships",
        ["family_id", "status"],
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_capture_relationships_family_status")
    op.execute("DROP TABLE IF EXISTS capture_relationships")
    op.execute("DROP TABLE IF EXISTS capture_topics")
    op.drop_index("ix_capture_embeddings_embedding", table_name="capture_embeddings")
    op.drop_table("capture_embeddings")
