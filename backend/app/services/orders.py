"""Implement version-bound previews, atomic placement, and order history."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.clock import utc_now
from app.core.errors import AppError
from app.models import (
    Cart,
    CartItem,
    City,
    Order,
    OrderEvent,
    OrderItem,
    OrderPreview,
    PreviewItem,
    Restaurant,
    UserProfile,
)
from app.policies.budget import check_budget, effective_budget
from app.policies.location import haversine_distance_km, travel_minutes
from app.policies.opening_hours import is_restaurant_open
from app.policies.safety import evaluate_dish
from app.schemas.commerce import (
    OrderEventResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
    PreviewItemResponse,
    PreviewResponse,
)

LIFECYCLE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = {"PLACED", "ACCEPTED"}


def _locked_cart(db: Session, user_id: UUID) -> Cart:
    """Lock the user's current cart and load all rows needed for checkout."""
    cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).joinedload(CartItem.dish))
        .where(Cart.user_id == user_id)
        .with_for_update()
    )
    if cart is None:
        raise AppError(404, "CART_NOT_FOUND", "The authenticated user's cart was not found.")
    return cart


def _locked_profile(db: Session, user_id: UUID) -> UserProfile:
    """Lock the current profile so checkout uses one stable policy version."""
    profile = db.scalar(
        select(UserProfile)
        .options(joinedload(UserProfile.city))
        .where(UserProfile.user_id == user_id)
        .with_for_update(of=UserProfile)
    )
    if profile is None:
        raise AppError(404, "PROFILE_NOT_FOUND", "The authenticated user's profile was not found.")
    return profile


def _eligible_restaurant(
    db: Session,
    cart: Cart,
    profile: UserProfile,
    now: datetime,
) -> Restaurant:
    """Require a non-empty single-restaurant cart and currently open restaurant."""
    if not cart.items or cart.restaurant_id is None:
        raise AppError(409, "EMPTY_CART", "Add at least one dish before previewing this order.")
    restaurant = db.get(Restaurant, cart.restaurant_id)
    if restaurant is None or any(item.dish.restaurant_id != cart.restaurant_id for item in cart.items):
        raise AppError(409, "PREVIEW_STALE", "The cart changed; review it and create a new preview.")
    if restaurant.city != profile.city.name:
        raise AppError(
            409,
            "CART_RESTAURANT_MISMATCH",
            "Your profile city changed; remove the current cart items before ordering in the new city.",
        )
    if not is_restaurant_open(restaurant.opens_at, restaurant.closes_at, now):
        raise AppError(409, "RESTAURANT_CLOSED", "This restaurant is closed; try again when it opens.")
    return restaurant


def _assert_safe(profile: UserProfile, cart: Cart) -> list[tuple[CartItem, str]]:
    """Recheck every cart line and return its current derived classification."""
    classifications: list[tuple[CartItem, str]] = []
    for item in cart.items:
        result = evaluate_dish(profile, item.dish)
        if result.allowed:
            classifications.append((item, result.food_classification))
            continue
        reason = result.reason_codes[0]
        message = (
            "Allergen information is unknown; choose a dish with known allergen data."
            if reason == "ALLERGEN_DATA_UNKNOWN"
            else "A dish is unavailable or no longer satisfies your profile; update the cart before checkout."
        )
        raise AppError(409, reason, message)
    return classifications


def _eta(profile: UserProfile, restaurant: Restaurant, items: list[CartItem]) -> int:
    """Calculate the cart ETA using city-centre distance and longest prep time."""
    distance = haversine_distance_km(
        profile.city.lat, profile.city.lng, restaurant.lat, restaurant.lng
    )
    return travel_minutes(distance) + max(item.dish.prep_minutes for item in items)


def create_preview(
    db: Session,
    user_id: UUID,
    order_budget_inr: int | None = None,
    *,
    now: datetime | None = None,
) -> PreviewResponse:
    """Persist a five-minute snapshot bound to the locked cart and profile versions."""
    issued_at = now or utc_now()
    cart = _locked_cart(db, user_id)
    profile = _locked_profile(db, user_id)
    restaurant = _eligible_restaurant(db, cart, profile, issued_at)
    classifications = _assert_safe(profile, cart)
    total = sum(item.quantity * item.dish.price_inr for item in cart.items)
    budget = effective_budget(profile.budget_inr, order_budget_inr)
    check_budget(total, budget)
    preview = OrderPreview(
        id=uuid4(),
        user_id=user_id,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        cart_version=cart.version,
        profile_version=profile.version,
        total_inr=total,
        effective_budget_inr=budget,
        order_budget_inr=order_budget_inr,
        requires_high_value_ack=total > 2000,
        created_at=issued_at,
        expires_at=issued_at + timedelta(minutes=5),
    )
    preview.items = [
        PreviewItem(
            id=uuid4(),
            dish_id=item.dish.id,
            name=item.dish.name,
            unit_price_inr=item.dish.price_inr,
            quantity=item.quantity,
            food_classification=food_class,
            contains_egg=item.dish.contains_egg,
            contains_meat_or_seafood=item.dish.contains_meat_or_seafood,
            allergens=list(item.dish.allergens) if item.dish.allergens is not None else None,
            prep_minutes=item.dish.prep_minutes,
        )
        for item, food_class in classifications
    ]
    db.add(preview)
    db.flush()
    return PreviewResponse(
        confirmation_id=preview.id,
        expires_at=preview.expires_at,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        city=profile.city.name,
        address=profile.address,
        items=[
            PreviewItemResponse(
                dish_id=item.dish_id,
                name=item.name,
                unit_price_inr=item.unit_price_inr,
                quantity=item.quantity,
                line_total_inr=item.quantity * item.unit_price_inr,
                food_classification=item.food_classification,
                contains_egg=item.contains_egg,
                allergens=item.allergens,
            )
            for item in preview.items
        ],
        total_inr=total,
        effective_budget_inr=budget,
        eta_minutes=_eta(profile, restaurant, cart.items),
        requires_high_value_ack=preview.requires_high_value_ack,
    )


def _item_snapshot_matches(item: CartItem, snapshot: PreviewItem, profile: UserProfile) -> bool:
    """Compare current menu facts with the immutable preview item snapshot."""
    current_class = evaluate_dish(profile, item.dish).food_classification
    return (
        item.dish_id == snapshot.dish_id
        and item.quantity == snapshot.quantity
        and item.dish.name == snapshot.name
        and item.dish.price_inr == snapshot.unit_price_inr
        and item.dish.contains_egg == snapshot.contains_egg
        and item.dish.contains_meat_or_seafood == snapshot.contains_meat_or_seafood
        and item.dish.allergens == snapshot.allergens
        and item.dish.prep_minutes == snapshot.prep_minutes
        and current_class == snapshot.food_classification
    )


def _order_eta_minutes(db: Session, orders: list[Order]) -> dict[UUID, int | None]:
    """Calculate saved-order ETAs in one query from city, restaurant, and preview snapshots."""
    if not orders:
        return {}
    expected_items = {order.id: len(order.items) for order in orders}
    rows = db.execute(
        select(
            Order.id,
            City.lat,
            City.lng,
            Restaurant.lat,
            Restaurant.lng,
            func.max(PreviewItem.prep_minutes),
            func.count(PreviewItem.id),
        )
        .select_from(Order)
        .outerjoin(City, City.name == Order.city_name)
        .outerjoin(Restaurant, Restaurant.id == Order.restaurant_id)
        .outerjoin(PreviewItem, PreviewItem.preview_id == Order.preview_id)
        .where(Order.id.in_(expected_items))
        .group_by(Order.id, City.lat, City.lng, Restaurant.lat, Restaurant.lng)
    )
    estimates: dict[UUID, int | None] = {}
    for order_id, city_lat, city_lng, restaurant_lat, restaurant_lng, prep_minutes, preview_item_count in rows:
        if (
            None in (city_lat, city_lng, restaurant_lat, restaurant_lng, prep_minutes)
            or preview_item_count != expected_items[order_id]
        ):
            estimates[order_id] = None
            continue
        distance = haversine_distance_km(city_lat, city_lng, restaurant_lat, restaurant_lng)
        estimates[order_id] = travel_minutes(distance) + prep_minutes
    return estimates


def place_order(
    db: Session,
    user_id: UUID,
    confirmation_id: UUID | None,
    acknowledge_high_value: bool = False,
    *,
    now: datetime | None = None,
    stage_seconds: int = 30,
) -> OrderResponse:
    """Atomically revalidate, consume one preview, place snapshots, and clear cart."""
    if confirmation_id is None:
        raise AppError(409, "CONFIRMATION_REQUIRED", "Create and review an order preview before placing it.")
    placed_at = now or utc_now()
    preview = db.scalar(
        select(OrderPreview)
        .options(selectinload(OrderPreview.items))
        .where(OrderPreview.id == confirmation_id)
        .with_for_update()
    )
    if preview is None or preview.user_id != user_id:
        raise AppError(404, "CONFIRMATION_NOT_FOUND", "The order confirmation was not found.")
    if preview.consumed_at is not None:
        raise AppError(409, "CONFIRMATION_USED", "This confirmation has already been used; create a new preview.")
    if preview.expires_at <= placed_at:
        raise AppError(409, "CONFIRMATION_EXPIRED", "This confirmation expired; create a new preview.")
    if preview.requires_high_value_ack and not acknowledge_high_value:
        raise AppError(
            409,
            "HIGH_VALUE_ACK_REQUIRED",
            f"Ask the user to explicitly acknowledge the ₹{preview.total_inr} total, then resend placement.",
        )

    cart = _locked_cart(db, user_id)
    profile = _locked_profile(db, user_id)
    if (
        cart.id != preview.cart_id
        or cart.version != preview.cart_version
        or profile.version != preview.profile_version
        or cart.restaurant_id != preview.restaurant_id
    ):
        raise AppError(409, "PREVIEW_STALE", "The cart or profile changed; review a fresh preview before placing.")
    if len(cart.items) != len(preview.items) or not all(
        any(_item_snapshot_matches(item, saved, profile) for item in cart.items) for saved in preview.items
    ):
        raise AppError(409, "PREVIEW_STALE", "Menu or cart details changed; create a new preview before placing.")
    restaurant = _eligible_restaurant(db, cart, profile, placed_at)
    _assert_safe(profile, cart)
    current_total = sum(item.quantity * item.dish.price_inr for item in cart.items)
    if current_total != preview.total_inr:
        raise AppError(409, "PREVIEW_STALE", "The current total changed; create a new preview before placing.")
    check_budget(current_total, preview.effective_budget_inr)

    order = Order(
        id=uuid4(),
        user_id=user_id,
        preview_id=preview.id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total_inr=current_total,
        order_budget_inr=preview.effective_budget_inr,
        city_name=profile.city.name,
        address=profile.address,
        placed_at=placed_at,
        next_transition_at=placed_at + timedelta(seconds=stage_seconds),
        version=1,
    )
    order.items = [
        OrderItem(
            id=uuid4(),
            dish_id=item.dish.id,
            name=item.dish.name,
            unit_price_inr=item.dish.price_inr,
            quantity=item.quantity,
            food_classification=evaluate_dish(profile, item.dish).food_classification,
            contains_egg=item.dish.contains_egg,
            contains_meat_or_seafood=item.dish.contains_meat_or_seafood,
            allergens=list(item.dish.allergens) if item.dish.allergens is not None else None,
        )
        for item in cart.items
    ]
    order.events = [
        OrderEvent(
            id=uuid4(),
            sequence=1,
            from_status=None,
            to_status="PLACED",
            created_at=placed_at,
            actor="user",
            reason=None,
        )
    ]
    db.add(order)
    preview.consumed_at = placed_at
    cart.items.clear()
    cart.restaurant_id = None
    cart.version += 1
    db.flush()
    eta_minutes = _order_eta_minutes(db, [order]).get(order.id)
    return _order_response(order, eta_minutes)


def _order_response(order: Order, eta_minutes: int | None) -> OrderResponse:
    """Serialize order snapshots, authoritative ETA, and lifecycle events."""
    return OrderResponse(
        id=order.id,
        status=order.status,
        restaurant_id=order.restaurant_id,
        total_inr=order.total_inr,
        order_budget_inr=order.order_budget_inr,
        city=order.city_name,
        address=order.address,
        placed_at=order.placed_at,
        next_transition_at=order.next_transition_at,
        eta_minutes=eta_minutes,
        items=[
            OrderItemResponse(
                dish_id=item.dish_id,
                name=item.name,
                unit_price_inr=item.unit_price_inr,
                quantity=item.quantity,
                line_total_inr=item.quantity * item.unit_price_inr,
                food_classification=item.food_classification,
                contains_egg=item.contains_egg,
                allergens=item.allergens,
            )
            for item in order.items
        ],
        events=[
            OrderEventResponse(
                sequence=event.sequence,
                from_status=event.from_status,
                to_status=event.to_status,
                created_at=event.created_at,
                actor=event.actor,
                reason=event.reason,
            )
            for event in sorted(order.events, key=lambda row: row.sequence)
        ],
    )


def list_orders(db: Session, user_id: UUID) -> OrderListResponse:
    """List recent orders belonging only to the authenticated user."""
    orders = db.scalars(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.user_id == user_id)
        .order_by(Order.placed_at.desc())
        .limit(100)
    ).all()
    eta_by_id = _order_eta_minutes(db, orders)
    return OrderListResponse(
        orders=[_order_response(order, eta_by_id.get(order.id)) for order in orders]
    )


def get_order(db: Session, user_id: UUID, order_id: UUID) -> OrderResponse:
    """Read an order and snapshots only when its owner matches the caller."""
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order_id, Order.user_id == user_id)
    )
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "The order was not found.")
    eta_minutes = _order_eta_minutes(db, [order]).get(order.id)
    return _order_response(order, eta_minutes)


def cancel_order(db: Session, user_id: UUID, order_id: UUID, *, now: datetime | None = None) -> OrderResponse:
    """Cancel only an owned PLACED or ACCEPTED order under its lifecycle lock."""
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order_id, Order.user_id == user_id)
        .with_for_update()
    )
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "The order was not found.")
    if order.status not in CANCELLABLE:
        raise AppError(409, "INVALID_ORDER_STATE", "Orders can be cancelled only before preparation starts.")
    sequence = len(order.events) + 1
    previous = order.status
    order.status = "CANCELLED"
    order.next_transition_at = None
    order.version += 1
    event = OrderEvent(
        id=uuid4(),
        sequence=sequence,
        from_status=previous,
        to_status="CANCELLED",
        created_at=now or utc_now(),
        actor="user",
        reason="customer_requested",
    )
    order.events.append(event)
    db.flush()
    eta_minutes = _order_eta_minutes(db, [order]).get(order.id)
    return _order_response(order, eta_minutes)


def process_due_orders(
    db: Session,
    *,
    now: datetime | None = None,
    stage_seconds: int = 30,
    batch_size: int = 100,
) -> int:
    """Advance due persisted orders sequentially and catch up from old deadlines."""
    current_time = now or utc_now()
    due_orders = db.scalars(
        select(Order)
        .where(
            Order.status.in_(LIFECYCLE[:-1]),
            Order.next_transition_at <= current_time,
        )
        .order_by(Order.next_transition_at, Order.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()
    transitions = 0
    for order in due_orders:
        sequence = db.scalar(
            select(func.coalesce(func.max(OrderEvent.sequence), 0)).where(OrderEvent.order_id == order.id)
        ) + 1
        while order.status in LIFECYCLE[:-1] and order.next_transition_at is not None and order.next_transition_at <= current_time:
            scheduled_time = order.next_transition_at
            next_status = LIFECYCLE[LIFECYCLE.index(order.status) + 1]
            previous = order.status
            order.status = next_status
            order.version += 1
            if next_status == "DELIVERED":
                order.next_transition_at = None
            else:
                order.next_transition_at = scheduled_time + timedelta(seconds=stage_seconds)
            db.add(
                OrderEvent(
                    id=uuid4(),
                    order_id=order.id,
                    sequence=sequence,
                    from_status=previous,
                    to_status=next_status,
                    created_at=scheduled_time,
                    actor="lifecycle_worker",
                    reason=None,
                )
            )
            transitions += 1
            sequence += 1
    db.flush()
    return transitions
