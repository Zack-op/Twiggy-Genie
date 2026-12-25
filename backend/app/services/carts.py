"""Implement locked, user-owned cart mutations and server-calculated totals."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.clock import utc_now
from app.core.errors import AppError
from app.models import Cart, CartItem, Dish, Restaurant, UserProfile
from app.policies.location import haversine_distance_km, travel_minutes
from app.policies.opening_hours import is_restaurant_open
from app.policies.safety import evaluate_dish
from app.schemas.commerce import CartItemResponse, CartResponse


def _load_locked_cart(db: Session, user_id: UUID) -> Cart:
    """Lock and load one cart with its current items and dishes for mutation."""
    cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).joinedload(CartItem.dish))
        .where(Cart.user_id == user_id)
        .with_for_update()
    )
    if cart is None:
        raise AppError(404, "CART_NOT_FOUND", "The authenticated user's cart was not found.")
    return cart


def _profile(db: Session, user_id: UUID, *, lock: bool = False) -> UserProfile:
    """Load profile and trusted city coordinates for cart safety and ETA."""
    statement = (
        select(UserProfile)
        .options(joinedload(UserProfile.city))
        .where(UserProfile.user_id == user_id)
    )
    if lock:
        statement = statement.with_for_update(of=UserProfile)
    profile = db.scalar(statement)
    if profile is None:
        raise AppError(404, "PROFILE_NOT_FOUND", "The authenticated user's profile was not found.")
    return profile


def _reject_unsafe(reason_codes: tuple[str, ...]) -> None:
    """Turn shared safety reasons into an actionable cart refusal."""
    if not reason_codes:
        return
    code = reason_codes[0]
    if code == "DISH_UNAVAILABLE":
        message = "This dish is unavailable; choose another available dish."
    elif code == "ALLERGEN_DATA_UNKNOWN":
        message = "Allergen information is unknown for this dish; choose a dish with known allergen data."
    elif code == "ALLERGEN_MATCH":
        message = "This dish matches a declared allergen; choose a different dish."
    else:
        message = "This dish does not satisfy the current dietary profile; choose another dish."
    raise AppError(409, code, message)


def _cart_response(db: Session, cart: Cart, profile: UserProfile) -> CartResponse:
    """Build current cart totals and ETA from database-owned prices and prep times."""
    items = sorted(cart.items, key=lambda item: (item.dish.name.casefold(), item.id.hex))
    rows = []
    for item in items:
        safety = evaluate_dish(profile, item.dish)
        rows.append(
            CartItemResponse(
                id=item.id,
                dish_id=item.dish_id,
                name=item.dish.name,
                unit_price_inr=item.dish.price_inr,
                quantity=item.quantity,
                line_total_inr=item.quantity * item.dish.price_inr,
                food_classification=safety.food_classification,
                allowed=safety.allowed,
                reason_codes=list(safety.reason_codes),
            )
        )
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    eta: int | None = None
    if restaurant is not None and items:
        distance = haversine_distance_km(
            profile.city.lat, profile.city.lng, restaurant.lat, restaurant.lng
        )
        eta = travel_minutes(distance) + max(item.dish.prep_minutes for item in items)
    return CartResponse(
        restaurant_id=cart.restaurant_id,
        restaurant_name=restaurant.name if restaurant else None,
        version=cart.version,
        items=rows,
        total_inr=sum(row.line_total_inr for row in rows),
        eta_minutes=eta,
    )


def read_cart(db: Session, user_id: UUID) -> CartResponse:
    """Return one caller-owned cart with live prices and approximate ETA."""
    cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).joinedload(CartItem.dish))
        .where(Cart.user_id == user_id)
    )
    if cart is None:
        raise AppError(404, "CART_NOT_FOUND", "The authenticated user's cart was not found.")
    return _cart_response(db, cart, _profile(db, user_id))


def add_cart_item(
    db: Session,
    user_id: UUID,
    dish_id: str,
    quantity: int,
    *,
    now: datetime | None = None,
) -> CartResponse:
    """Add only a safe, available dish from an open single-cart restaurant."""
    if quantity < 1:
        raise AppError(422, "INVALID_QUANTITY", "Quantity must be a positive whole number.")
    cart = _load_locked_cart(db, user_id)
    profile = _profile(db, user_id, lock=True)
    dish = db.scalar(select(Dish).where(Dish.id == dish_id))
    if dish is None:
        raise AppError(404, "DISH_NOT_FOUND", "The requested dish was not found.")
    safety = evaluate_dish(profile, dish)
    if not safety.allowed:
        _reject_unsafe(safety.reason_codes)
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise AppError(404, "RESTAURANT_NOT_FOUND", "The restaurant for this dish was not found.")
    if restaurant.city != profile.city.name:
        raise AppError(404, "DISH_NOT_FOUND", "The requested dish was not found in your city.")
    if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id:
        raise AppError(
            409,
            "CART_RESTAURANT_MISMATCH",
            "Your cart contains another restaurant's dishes; remove them before adding this dish.",
        )
    if not is_restaurant_open(restaurant.opens_at, restaurant.closes_at, now or utc_now()):
        raise AppError(409, "RESTAURANT_CLOSED", "This restaurant is closed; try again when it opens.")
    existing = next((item for item in cart.items if item.dish_id == dish.id), None)
    if existing is not None:
        existing.quantity += quantity
    else:
        cart.items.append(CartItem(id=uuid4(), dish_id=dish.id, quantity=quantity))
    cart.restaurant_id = restaurant.id
    cart.version += 1
    db.flush()
    return _cart_response(db, cart, profile)


def update_cart_item(
    db: Session,
    user_id: UUID,
    item_id: UUID,
    quantity: int,
) -> CartResponse:
    """Change quantity only for an owned line that still passes food-safety checks."""
    if quantity < 1:
        raise AppError(422, "INVALID_QUANTITY", "Quantity must be a positive whole number.")
    cart = _load_locked_cart(db, user_id)
    profile = _profile(db, user_id, lock=True)
    item = next((row for row in cart.items if row.id == item_id), None)
    if item is None:
        raise AppError(404, "CART_ITEM_NOT_FOUND", "The cart item was not found.")
    safety = evaluate_dish(profile, item.dish)
    if not safety.allowed:
        _reject_unsafe(safety.reason_codes)
    item.quantity = quantity
    cart.version += 1
    db.flush()
    return _cart_response(db, cart, profile)


def delete_cart_item(db: Session, user_id: UUID, item_id: UUID) -> CartResponse:
    """Remove one owned cart line and clear restaurant identity when the cart empties."""
    cart = _load_locked_cart(db, user_id)
    profile = _profile(db, user_id, lock=True)
    item = next((row for row in cart.items if row.id == item_id), None)
    if item is None:
        raise AppError(404, "CART_ITEM_NOT_FOUND", "The cart item was not found.")
    cart.items.remove(item)
    if not cart.items:
        cart.restaurant_id = None
    cart.version += 1
    db.flush()
    return _cart_response(db, cart, profile)
