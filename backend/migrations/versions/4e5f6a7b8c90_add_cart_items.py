"""Add versioned cart line items after the cart owner table exists."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "4e5f6a7b8c90"
down_revision: Union[str, Sequence[str], None] = "3b4c7d9e1f02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create cart items with one positive-quantity row per dish and cart."""
    op.create_table(
        "cart_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_cart_items_quantity"),
        sa.ForeignKeyConstraint(["cart_id"], ["carts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
    )
    op.create_index("ix_cart_items_cart", "cart_items", ["cart_id"])


def downgrade() -> None:
    """Remove phase-seven cart lines without removing carts or users."""
    op.drop_index("ix_cart_items_cart", table_name="cart_items")
    op.drop_table("cart_items")
