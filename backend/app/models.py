from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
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

    contains_meat_or_seafood: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True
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


class City(Base):
    """Store canonical supported cities and their no-address ETA coordinates."""

    __tablename__ = "cities"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")

    profiles: Mapped[list[UserProfile]] = relationship(back_populates="city")


class User(Base):
    """Persist account identity while allowing evaluation users without passwords."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("uq_users_email_normalized", func.lower(email), unique=True),
    )

    profile: Mapped[UserProfile] = relationship(back_populates="user", uselist=False)
    sessions: Mapped[list[AuthSession]] = relationship(back_populates="user")
    cart: Mapped[Cart] = relationship(back_populates="user", uselist=False)
    orders: Mapped[list[Order]] = relationship(back_populates="user")


class UserProfile(Base):
    """Store a user's canonical city, dietary constraints, address, and budget."""

    __tablename__ = "user_profiles"

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    city_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("cities.code", ondelete="RESTRICT"), nullable=False
    )
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    diet: Mapped[str] = mapped_column(String(16), nullable=False)
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(String(100)), nullable=False, default=list, server_default="{}"
    )
    budget_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_profiles_diet"),
        CheckConstraint("budget_inr >= 0", name="ck_profiles_budget"),
        CheckConstraint("version > 0", name="ck_profiles_version"),
        Index("ix_profiles_city", "city_code"),
    )

    user: Mapped[User] = relationship(back_populates="profile")
    city: Mapped[City] = relationship(back_populates="profiles")


class AuthSession(Base):
    """Store revocable token hashes and their expiry without storing bearer secrets."""

    __tablename__ = "auth_sessions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_auth_sessions_user_expiry", "user_id", "expires_at"),)

    user: Mapped[User] = relationship(back_populates="sessions")


class Cart(Base):
    """Maintain one versioned current cart for each account."""

    __tablename__ = "carts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (CheckConstraint("version > 0", name="ck_carts_version"),)

    user: Mapped[User] = relationship(back_populates="cart")
    items: Mapped[list[CartItem]] = relationship(back_populates="cart", cascade="all, delete-orphan")


class CartItem(Base):
    """Store positive dish quantities in a user's current cart."""

    __tablename__ = "cart_items"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    cart_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
        CheckConstraint("quantity > 0", name="ck_cart_items_quantity"),
        Index("ix_cart_items_cart", "cart_id"),
    )

    cart: Mapped[Cart] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship()


class OrderPreview(Base):
    """Persist short-lived, version-bound checkout confirmations."""

    __tablename__ = "order_previews"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    cart_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("carts.id", ondelete="RESTRICT"), nullable=False
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    total_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_budget_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    order_budget_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requires_high_value_ack: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("total_inr >= 0", name="ck_order_previews_total"),
        CheckConstraint("effective_budget_inr >= 0", name="ck_order_previews_budget"),
        CheckConstraint(
            "order_budget_inr IS NULL OR order_budget_inr >= 0",
            name="ck_order_previews_order_budget",
        ),
        CheckConstraint(
            "cart_version > 0 AND profile_version > 0",
            name="ck_order_previews_versions",
        ),
        CheckConstraint(
            "requires_high_value_ack = (total_inr > 2000)",
            name="ck_order_previews_high_value_ack",
        ),
        CheckConstraint("expires_at > created_at", name="ck_order_previews_expiry"),
        Index("ix_order_previews_user_expiry", "user_id", "expires_at"),
    )

    items: Mapped[list[PreviewItem]] = relationship(back_populates="preview", cascade="all, delete-orphan")


class PreviewItem(Base):
    """Freeze menu and quantity facts shown to the user at preview time."""

    __tablename__ = "preview_items"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    preview_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("order_previews.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    unit_price_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    food_classification: Mapped[str] = mapped_column(String(24), nullable=False)
    contains_egg: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_meat_or_seafood: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    allergens: Mapped[list[str] | None] = mapped_column(ARRAY(String(100)), nullable=True)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("unit_price_inr >= 0", name="ck_preview_items_price"),
        CheckConstraint("quantity > 0", name="ck_preview_items_quantity"),
        CheckConstraint("food_classification IN ('vegetarian', 'egg', 'non_vegetarian', 'unknown')", name="ck_preview_items_class"),
        UniqueConstraint("preview_id", "dish_id", name="uq_preview_items_preview_dish"),
    )

    preview: Mapped[OrderPreview] = relationship(back_populates="items")


class Order(Base):
    """Persist placed order state and immutable checkout summary."""

    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    preview_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("order_previews.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PLACED")
    total_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    order_budget_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    city_name: Mapped[str] = mapped_column(String(80), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_transition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        CheckConstraint("status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')", name="ck_orders_status"),
        CheckConstraint("total_inr >= 0", name="ck_orders_total"),
        CheckConstraint("order_budget_inr >= 0", name="ck_orders_budget"),
        CheckConstraint("version > 0", name="ck_orders_version"),
        Index("ix_orders_user_placed", "user_id", "placed_at"),
        Index("ix_orders_due", "status", "next_transition_at"),
    )

    user: Mapped[User] = relationship(back_populates="orders")
    items: Mapped[list[OrderItem]] = relationship(back_populates="order", cascade="all, delete-orphan")
    events: Mapped[list[OrderEvent]] = relationship(back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    """Retain placed dish details even after the live menu changes."""

    __tablename__ = "order_items"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("dishes.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    unit_price_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    food_classification: Mapped[str] = mapped_column(String(24), nullable=False)
    contains_egg: Mapped[bool] = mapped_column(Boolean, nullable=False)
    contains_meat_or_seafood: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    allergens: Mapped[list[str] | None] = mapped_column(ARRAY(String(100)), nullable=True)

    __table_args__ = (
        CheckConstraint("unit_price_inr >= 0", name="ck_order_items_price"),
        CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        CheckConstraint("food_classification IN ('vegetarian', 'egg', 'non_vegetarian', 'unknown')", name="ck_order_items_class"),
    )

    order: Mapped[Order] = relationship(back_populates="items")


class OrderEvent(Base):
    """Record each lifecycle transition for auditable order tracking."""

    __tablename__ = "order_events"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(160), nullable=True)

    __table_args__ = (
        UniqueConstraint("order_id", "sequence", name="uq_order_events_sequence"),
        CheckConstraint("sequence > 0", name="ck_order_events_sequence"),
        CheckConstraint(
            "to_status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_events_to_status",
        ),
        CheckConstraint(
            "from_status IS NULL OR from_status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_events_from_status",
        ),
    )

    order: Mapped[Order] = relationship(back_populates="events")
