"""Create probe receipts for the staging walking skeleton.

Revision ID: 0001
Revises:
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "probe_receipts",
        sa.Column("principal_id", sa.String(64), nullable=False),
        sa.Column("probe_id", sa.Uuid(), nullable=False),
        sa.Column(
            "persisted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("principal_id", "probe_id", name="pk_probe_receipts"),
    )


def downgrade() -> None:
    op.drop_table("probe_receipts")
