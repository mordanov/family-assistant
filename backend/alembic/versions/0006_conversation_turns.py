"""Persist member conversation messages and single-use interactions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(9), nullable=False),
        sa.Column("text", sa.Text()),
        sa.Column("supersedes_seq", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("conversation_id", "seq"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="role"),
    )
    op.create_index("ix_conversation_messages_capture_id", "conversation_messages", ["capture_id"])
    op.create_index(
        "uq_conversation_messages_capture_user",
        "conversation_messages",
        ["capture_id"],
        unique=True,
        postgresql_where=sa.text("role = 'user'"),
    )
    op.create_table(
        "pending_interactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("conversation_messages.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "response_capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="SET NULL"),
            unique=True,
        ),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("options", JSONB(), nullable=False),
        sa.Column("resolution", JSONB()),
        sa.Column("resolution_key", sa.Uuid()),
        sa.Column("resolution_hash", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("type IN ('clarification', 'choice')", name="type"),
        sa.CheckConstraint("status IN ('pending', 'resolved', 'cancelled')", name="status"),
    )
    op.create_index(
        "ix_pending_interactions_conversation_id_id",
        "pending_interactions",
        ["conversation_id", "id"],
    )
    op.execute("""
        INSERT INTO conversation_messages
            (id, conversation_id, capture_id, seq, role, text, created_at)
        SELECT id, conversation_id, id,
               row_number() OVER (PARTITION BY conversation_id ORDER BY created_at, id),
               'user', coalesce(text, url), created_at
        FROM captures
    """)


def downgrade() -> None:
    op.drop_table("pending_interactions")
    op.drop_table("conversation_messages")
