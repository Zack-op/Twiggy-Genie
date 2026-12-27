"""Define typed contracts for catalogue, cart, checkout, and order routes."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class RequestModel(BaseModel):
    """Reject unsupported request keys so clients cannot pass ignored authority fields."""

    model_config = ConfigDict(extra="forbid")


class RestaurantSummary(BaseModel):
    """Show safe catalogue facts without restaurant-provided description text."""

    id: str
    name: str
    city: str
    area: str
    cuisines: list[str]
    rating: float
    eta_minutes: int
    minimum_price_inr: int


class DishSafetyResponse(BaseModel):
    """Expose the central food classification and policy decision."""

    allowed: bool
    food_classification: str
    contains_egg: bool
    reason_codes: list[str]


class MenuDishResponse(DishSafetyResponse):
    """Return menu details and their computed safety decision."""

    id: str
    name: str
    price_inr: int
    allergens: list[str] | None
    spice_level: str
    prep_minutes: int
    available: bool


class MenuResponse(BaseModel):
    """Group safe menu data under one restaurant without its description."""

    restaurant_id: str
    restaurant_name: str
    dishes: list[MenuDishResponse]


class AddCartItemRequest(RequestModel):
    """Accept only a dish identifier and a positive whole-number quantity."""

    dish_id: str = Field(min_length=1, max_length=32)
    quantity: StrictInt = Field(gt=0)


class UpdateCartItemRequest(RequestModel):
    """Validate a positive replacement quantity for an owned cart item."""

    quantity: StrictInt = Field(gt=0)


class CartItemResponse(BaseModel):
    """Return current server-owned dish price and quantity for one cart line."""

    id: UUID
    dish_id: str
    name: str
    unit_price_inr: int
    quantity: int
    line_total_inr: int
    food_classification: str
    allowed: bool
    reason_codes: list[str]


class CartResponse(BaseModel):
    """Return the authenticated user's current cart and calculated delivery ETA."""

    restaurant_id: str | None
    restaurant_name: str | None
    version: int
    items: list[CartItemResponse]
    total_inr: int
    eta_minutes: int | None


class PreviewRequest(RequestModel):
    """Accept an optional explicit per-order budget and no client totals."""

    order_budget_inr: StrictInt | None = Field(default=None, ge=0)


class PreviewItemResponse(BaseModel):
    """Show an immutable item summary generated from current menu data."""

    dish_id: str
    name: str
    unit_price_inr: int
    quantity: int
    line_total_inr: int
    food_classification: str
    contains_egg: bool
    allergens: list[str] | None


class PreviewResponse(BaseModel):
    """Return the server-owned short-lived confirmation and checkout summary."""

    confirmation_id: UUID
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    city: str
    address: str | None
    items: list[PreviewItemResponse]
    total_inr: int
    effective_budget_inr: int
    eta_minutes: int
    requires_high_value_ack: bool


class PlaceOrderRequest(RequestModel):
    """Require a prior server confirmation and explicit high-value acknowledgement."""

    confirmation_id: UUID | None = None
    acknowledge_high_value: bool = False


class OrderItemResponse(BaseModel):
    """Return placed item snapshots rather than mutable current menu rows."""

    dish_id: str | None
    name: str
    unit_price_inr: int
    quantity: int
    line_total_inr: int
    food_classification: str
    contains_egg: bool
    allergens: list[str] | None


class OrderEventResponse(BaseModel):
    """Describe one persisted lifecycle transition."""

    sequence: int
    from_status: str | None
    to_status: str
    created_at: datetime
    actor: str
    reason: str | None


class OrderResponse(BaseModel):
    """Return an owned order with its immutable item and event history."""

    id: UUID
    status: str
    restaurant_id: str
    total_inr: int
    order_budget_inr: int
    city: str
    address: str | None
    placed_at: datetime
    next_transition_at: datetime | None
    eta_minutes: int | None
    items: list[OrderItemResponse]
    events: list[OrderEventResponse]


class OrderListResponse(BaseModel):
    """Wrap a typed list of the authenticated user's orders."""

    model_config = ConfigDict(extra="forbid")

    orders: list[OrderResponse]
