"""Store original captures, conversation anchors and versioned processing results."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("families.id"), nullable=False),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("family_id", "owner_id"),
    )
    op.create_table(
        "captures",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("families.id"), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("conversations.id"), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("text", sa.Text()),
        sa.Column("url", sa.Text()),
        sa.Column("transcript", sa.Text()),
        sa.Column("visibility", sa.String(8), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("failure_code", sa.String(64)),
        sa.Column("failure_retryable", sa.Boolean(), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("client_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("family_id", "created_by", "idempotency_key"),
        sa.CheckConstraint("visibility IN ('family', 'private')", name="visibility"),
        sa.CheckConstraint(
            "status IN ('received', 'processing', 'processed', 'needs_review', 'failed')",
            name="status",
        ),
    )
    op.create_index("ix_captures_family_id_id", "captures", ["family_id", "id"])
    op.create_table(
        "capture_attachments",
        sa.Column("attachment_id", sa.Uuid(), sa.ForeignKey("attachments.id"), primary_key=True),
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.UniqueConstraint("capture_id", "position"),
    )
    op.create_table(
        "capture_processing_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("captures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("capture_id", "number", name="uq_capture_processing_runs_number"),
        sa.UniqueConstraint(
            "capture_id", "idempotency_key", name="uq_capture_processing_runs_idempotency"
        ),
        sa.CheckConstraint(
            "status IN ('received', 'processing', 'processed', 'needs_review', 'failed')",
            name="status",
        ),
    )
    op.create_table(
        "capture_interpretations",
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("capture_processing_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("result", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("capture_interpretations")
    op.drop_table("capture_processing_runs")
    op.drop_table("capture_attachments")
    op.drop_table("captures")
    op.drop_table("conversations")
