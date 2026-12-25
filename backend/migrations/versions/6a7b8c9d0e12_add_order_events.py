"""Add durable order lifecycle event history."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "6a7b8c9d0e12"
down_revision: Union[str, Sequence[str], None] = "5f6a7b8c9d01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create a sequence-unique event table for persisted lifecycle transitions."""
    op.create_table(
        "order_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=160), nullable=True),
        sa.CheckConstraint("sequence > 0", name="ck_order_events_sequence"),
        sa.CheckConstraint(
            "to_status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_events_to_status",
        ),
        sa.CheckConstraint(
            "from_status IS NULL OR from_status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_events_from_status",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", "sequence", name="uq_order_events_sequence"),
    )


def downgrade() -> None:
    """Remove lifecycle history without dropping orders."""
    op.drop_table("order_events")
