"""Add canonical cities and independent dish meat/seafood classification facts."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "8a6f97b2d3e1"
down_revision: Union[str, Sequence[str], None] = "5cc035b9ba81"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add city coordinates and backfill the approved classification mapping."""
    op.create_table(
        "cities",
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.CheckConstraint("lat >= -90 AND lat <= 90", name="ck_cities_lat"),
        sa.CheckConstraint("lng >= -180 AND lng <= 180", name="ck_cities_lng"),
        sa.PrimaryKeyConstraint("code"),
        sa.UniqueConstraint("name", name="uq_cities_name"),
    )
    op.bulk_insert(
        sa.table(
            "cities",
            sa.column("code", sa.String),
            sa.column("name", sa.String),
            sa.column("lat", sa.Float),
            sa.column("lng", sa.Float),
            sa.column("timezone", sa.String),
        ),
        [
            {"code": "bengaluru", "name": "Bengaluru", "lat": 12.9716, "lng": 77.5946, "timezone": "Asia/Kolkata"},
            {"code": "mumbai", "name": "Mumbai", "lat": 19.0760, "lng": 72.8777, "timezone": "Asia/Kolkata"},
            {"code": "delhi", "name": "Delhi", "lat": 28.6139, "lng": 77.2090, "timezone": "Asia/Kolkata"},
            {"code": "hyderabad", "name": "Hyderabad", "lat": 17.3850, "lng": 78.4867, "timezone": "Asia/Kolkata"},
            {"code": "chennai", "name": "Chennai", "lat": 13.0827, "lng": 80.2707, "timezone": "Asia/Kolkata"},
            {"code": "pune", "name": "Pune", "lat": 18.5204, "lng": 73.8567, "timezone": "Asia/Kolkata"},
        ],
    )
    op.add_column("dishes", sa.Column("contains_meat_or_seafood", sa.Boolean(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE dishes SET contains_meat_or_seafood = "
            "CASE WHEN veg = TRUE AND contains_egg = FALSE THEN FALSE "
            "WHEN veg = FALSE AND contains_egg = TRUE THEN FALSE "
            "WHEN veg = FALSE AND contains_egg = FALSE THEN TRUE ELSE NULL END"
        )
    )
    op.create_check_constraint(
        "ck_dishes_veg_source_consistency",
        "dishes",
        "contains_meat_or_seafood IS NULL OR "
        "veg = (NOT contains_egg AND NOT contains_meat_or_seafood)",
    )
    op.create_check_constraint(
        "ck_dishes_jain_source_consistency",
        "dishes",
        "NOT jain_friendly OR (NOT contains_egg AND contains_meat_or_seafood IS NOT TRUE)",
    )


def downgrade() -> None:
    """Remove only the additive city and classification schema."""
    op.drop_constraint("ck_dishes_jain_source_consistency", "dishes", type_="check")
    op.drop_constraint("ck_dishes_veg_source_consistency", "dishes", type_="check")
    op.drop_column("dishes", "contains_meat_or_seafood")
    op.drop_table("cities")
