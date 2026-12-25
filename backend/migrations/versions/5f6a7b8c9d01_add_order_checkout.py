"""Add server-side checkout previews and durable order snapshots."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "5f6a7b8c9d01"
down_revision: Union[str, Sequence[str], None] = "4e5f6a7b8c90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create preview and order records while preserving the foundation tables."""
    op.create_table(
        "order_previews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=32), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("total_inr", sa.Integer(), nullable=False),
        sa.Column("effective_budget_inr", sa.Integer(), nullable=False),
        sa.Column("order_budget_inr", sa.Integer(), nullable=True),
        sa.Column("requires_high_value_ack", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("total_inr >= 0", name="ck_order_previews_total"),
        sa.CheckConstraint("effective_budget_inr >= 0", name="ck_order_previews_budget"),
        sa.CheckConstraint("order_budget_inr IS NULL OR order_budget_inr >= 0", name="ck_order_previews_order_budget"),
        sa.CheckConstraint("cart_version > 0 AND profile_version > 0", name="ck_order_previews_versions"),
        sa.CheckConstraint("requires_high_value_ack = (total_inr > 2000)", name="ck_order_previews_high_value_ack"),
        sa.CheckConstraint("expires_at > created_at", name="ck_order_previews_expiry"),
        sa.ForeignKeyConstraint(["cart_id"], ["carts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_previews_user_expiry", "order_previews", ["user_id", "expires_at"])
    op.create_table(
        "preview_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("preview_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("unit_price_inr", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("food_classification", sa.String(length=24), nullable=False),
        sa.Column("contains_egg", sa.Boolean(), nullable=False),
        sa.Column("contains_meat_or_seafood", sa.Boolean(), nullable=True),
        sa.Column("allergens", postgresql.ARRAY(sa.String(length=100)), nullable=True),
        sa.Column("prep_minutes", sa.Integer(), nullable=False),
        sa.CheckConstraint("unit_price_inr >= 0", name="ck_preview_items_price"),
        sa.CheckConstraint("quantity > 0", name="ck_preview_items_quantity"),
        sa.CheckConstraint("food_classification IN ('vegetarian', 'egg', 'non_vegetarian', 'unknown')", name="ck_preview_items_class"),
        sa.ForeignKeyConstraint(["preview_id"], ["order_previews.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("preview_id", "dish_id", name="uq_preview_items_preview_dish"),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("preview_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("total_inr", sa.Integer(), nullable=False),
        sa.Column("order_budget_inr", sa.Integer(), nullable=False),
        sa.Column("city_name", sa.String(length=80), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_transition_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')", name="ck_orders_status"),
        sa.CheckConstraint("total_inr >= 0", name="ck_orders_total"),
        sa.CheckConstraint("order_budget_inr >= 0", name="ck_orders_budget"),
        sa.CheckConstraint("version > 0", name="ck_orders_version"),
        sa.ForeignKeyConstraint(["preview_id"], ["order_previews.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("preview_id", name="uq_orders_preview"),
    )
    op.create_index("ix_orders_user_placed", "orders", ["user_id", "placed_at"])
    op.create_index("ix_orders_due", "orders", ["status", "next_transition_at"])
    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=32), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("unit_price_inr", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("food_classification", sa.String(length=24), nullable=False),
        sa.Column("contains_egg", sa.Boolean(), nullable=False),
        sa.Column("contains_meat_or_seafood", sa.Boolean(), nullable=True),
        sa.Column("allergens", postgresql.ARRAY(sa.String(length=100)), nullable=True),
        sa.CheckConstraint("unit_price_inr >= 0", name="ck_order_items_price"),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        sa.CheckConstraint("food_classification IN ('vegetarian', 'egg', 'non_vegetarian', 'unknown')", name="ck_order_items_class"),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Remove checkout tables while preserving users, carts, and menu data."""
    op.drop_table("order_items")
    op.drop_index("ix_orders_due", table_name="orders")
    op.drop_index("ix_orders_user_placed", table_name="orders")
    op.drop_table("orders")
    op.drop_table("preview_items")
    op.drop_index("ix_order_previews_user_expiry", table_name="order_previews")
    op.drop_table("order_previews")
