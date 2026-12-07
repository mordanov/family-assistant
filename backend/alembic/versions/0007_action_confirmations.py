"""Store exact action snapshots with private confirmations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pending_interactions", sa.Column("action_snapshot", JSONB()))
    op.add_column("pending_interactions", sa.Column("cancelled_at", sa.DateTime(timezone=True)))
    op.drop_constraint(op.f("ck_pending_interactions_type"), "pending_interactions", type_="check")
    op.create_check_constraint(
        "type", "pending_interactions", "type IN ('clarification', 'choice', 'confirmation')"
    )
    op.create_check_constraint(
        "action", "pending_interactions", "(type = 'confirmation') = (action_snapshot IS NOT NULL)"
    )


def downgrade() -> None:
    op.execute("DELETE FROM pending_interactions WHERE type = 'confirmation'")
    for name in ("action", "type"):
        op.drop_constraint(
            op.f(f"ck_pending_interactions_{name}"), "pending_interactions", type_="check"
        )
    op.create_check_constraint(
        "type", "pending_interactions", "type IN ('clarification', 'choice')"
    )
    op.drop_column("pending_interactions", "action_snapshot")
    op.drop_column("pending_interactions", "cancelled_at")
