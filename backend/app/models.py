from __future__ import annotations

from datetime import time
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Restaurant(Base):
    __tablename__ = "restaurants"

    __table_args__ = (
        CheckConstraint(
            "rating >= 0 AND rating <= 5",
            name="ck_restaurants_rating"
        ),
        CheckConstraint(
            "lat >= -90 AND lat <= 90",
            name="ck_restaurants_lat"
        ),
        CheckConstraint(
            "lng >= -180 AND lng <= 180",
            name="ck_restaurants_lng"
        ),
        Index(
            "ix_restaurants_city",
            "city"
        ),
        Index(
            "ix_restaurants_cuisines_gin",
            "cuisines",
            postgresql_using="gin"
        ),
    )

    # Primary key
    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True
    )

    # Basic restaurant information
    name: Mapped[str] = mapped_column(
        String(160),
        nullable=False
    )

    city: Mapped[str] = mapped_column(
        String(80),
        nullable=False
    )

    area: Mapped[str] = mapped_column(
        String(120),
        nullable=False
    )

    # Multiple cuisine classifications
    cuisines: Mapped[list[str]] = mapped_column(
        ARRAY(String(80)),
        nullable=False
    )

    rating: Mapped[Decimal] = mapped_column(
        Numeric(2, 1),
        nullable=False
    )

    # Geographic coordinates
    lat: Mapped[float] = mapped_column(
        Float,
        nullable=False
    )

    lng: Mapped[float] = mapped_column(
        Float,
        nullable=False
    )

    # Operating hours
    opens_at: Mapped[time] = mapped_column(
        Time,
        nullable=False
    )

    closes_at: Mapped[time] = mapped_column(
        Time,
        nullable=False
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    # One restaurant has multiple dishes
    dishes: Mapped[list[Dish]] = relationship(
        back_populates="restaurant"
    )


class Dish(Base):
    __tablename__ = "dishes"

    __table_args__ = (
        CheckConstraint(
            "price_inr >= 0",
            name="ck_dishes_price"
        ),
        CheckConstraint(
            "prep_minutes > 0",
            name="ck_dishes_prep_time"
        ),
        CheckConstraint(
            "spice_level IN ('mild', 'medium', 'hot')",
            name="ck_dishes_spice_level"
        ),
        Index(
            "ix_dishes_restaurant_available",
            "restaurant_id",
            "available"
        ),
        Index(
            "ix_dishes_allergens_gin",
            "allergens",
            postgresql_using="gin"
        ),
    )

    # Primary key
    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True
    )

    # Foreign key to restaurants
    restaurant_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "restaurants.id",
            ondelete="RESTRICT"
        ),
        nullable=False
    )

    name: Mapped[str] = mapped_column(
        String(160),
        nullable=False
    )

    price_inr: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    # Dietary classifications
    veg: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False
    )

    contains_egg: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False
    )

    jain_friendly: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False
    )

    spice_level: Mapped[str] = mapped_column(
        String(10),
        nullable=False
    )

    # NULL and [] must remain different
    allergens: Mapped[list[str] | None] = mapped_column(
        ARRAY(String(50)),
        nullable=True
    )

    prep_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    available: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False
    )

    # Each dish belongs to one restaurant
    restaurant: Mapped[Restaurant] = relationship(
        back_populates="dishes"
    )