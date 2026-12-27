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
    """Preserve the original additive cart operation through the shared mutation service."""
    return mutate_cart_item(db, user_id, dish_id, quantity, now=now)


def _validated_dish(
    db: Session,
    profile: UserProfile,
    dish_id: str,
    now: datetime,
) -> tuple[Dish, Restaurant]:
    """Validate a positive cart mutation without changing any persisted cart rows."""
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
    if not is_restaurant_open(restaurant.opens_at, restaurant.closes_at, now):
        raise AppError(409, "RESTAURANT_CLOSED", "This restaurant is closed; try again when it opens.")
    return dish, restaurant


def mutate_cart_item(
    db: Session,
    user_id: UUID,
    dish_id: str | None,
    quantity: int,
    *,
    mode: str = "add",
    replace_dish_id: str | None = None,
    switch_restaurant: bool = False,
    expected_cart_version: int | None = None,
    now: datetime | None = None,
    item_id: UUID | None = None,
) -> CartResponse:
    """Apply one validated, versioned cart add, set/remove, replacement, or switch."""
    if mode not in {"add", "set"}:
        raise AppError(422, "INVALID_CART_MUTATION", "Cart mode must be add or set.")
    if quantity < 0 or (mode == "add" and quantity == 0):
        raise AppError(422, "INVALID_QUANTITY", "Adds require a positive quantity; set mode accepts zero only to remove.")
    if item_id is not None and (mode != "set" or dish_id is not None):
        raise AppError(422, "INVALID_CART_MUTATION", "An internal cart item ID can be used only for a set operation.")
    if mode == "set" and (switch_restaurant or replace_dish_id is not None):
        raise AppError(422, "INVALID_CART_MUTATION", "Set mode cannot replace or switch restaurants.")
    if switch_restaurant and (mode != "add" or replace_dish_id is not None or expected_cart_version is None):
        raise AppError(422, "INVALID_CART_MUTATION", "A restaurant switch requires add mode, no replacement item, and an expected cart version.")
    if replace_dish_id is not None and mode != "add":
        raise AppError(422, "INVALID_CART_MUTATION", "Dish replacement requires add mode.")
    if mode == "add" and dish_id is None:
        raise AppError(422, "INVALID_CART_MUTATION", "Add mode requires a dish ID.")
    if mode == "set" and dish_id is None and item_id is None:
        raise AppError(422, "INVALID_CART_MUTATION", "Set mode requires an existing dish or cart item ID.")

    cart = _load_locked_cart(db, user_id)
    profile = _profile(db, user_id, lock=True)
    if expected_cart_version is not None and expected_cart_version != cart.version:
        raise AppError(409, "CART_VERSION_CONFLICT", "The cart changed; refresh it before applying this change.")

    existing_item: CartItem | None = None
    if item_id is not None:
        existing_item = next((row for row in cart.items if row.id == item_id), None)
        if existing_item is None:
            raise AppError(404, "CART_ITEM_NOT_FOUND", "The cart item was not found.")
        dish_id = existing_item.dish_id

    if mode == "set":
        existing_item = existing_item or next((row for row in cart.items if row.dish_id == dish_id), None)
        if existing_item is None:
            raise AppError(404, "CART_ITEM_NOT_FOUND", "The cart item was not found.")
        if quantity == 0:
            cart.items.remove(existing_item)
            if not cart.items:
                cart.restaurant_id = None
        else:
            _validated_dish(db, profile, existing_item.dish_id, now or utc_now())
            existing_item.quantity = quantity
    else:
        assert dish_id is not None
        dish, restaurant = _validated_dish(db, profile, dish_id, now or utc_now())
        if switch_restaurant:
            cart.items.clear()
            cart.restaurant_id = restaurant.id
            cart.items.append(CartItem(id=uuid4(), dish_id=dish.id, quantity=quantity))
        elif replace_dish_id is not None:
            if replace_dish_id == dish.id:
                raise AppError(422, "INVALID_CART_MUTATION", "The replacement dish must differ from the current dish.")
            old_item = next((row for row in cart.items if row.dish_id == replace_dish_id), None)
            if old_item is None:
                raise AppError(404, "CART_ITEM_NOT_FOUND", "The dish to replace was not found in the cart.")
            if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id:
                raise AppError(
                    409,
                    "CART_RESTAURANT_MISMATCH",
                    f"Ask the customer before replacing the cart. Requested restaurant: {restaurant.name}",
                )
            new_item = next((row for row in cart.items if row.dish_id == dish.id), None)
            if new_item is None:
                old_item.dish = dish
                old_item.dish_id = dish.id
                old_item.quantity = quantity
            else:
                new_item.quantity = quantity
                cart.items.remove(old_item)
            cart.restaurant_id = restaurant.id
        else:
            if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id:
                raise AppError(
                    409,
                    "CART_RESTAURANT_MISMATCH",
                    f"Ask the customer before replacing the cart. Requested restaurant: {restaurant.name}",
                )
            existing_item = next((row for row in cart.items if row.dish_id == dish.id), None)
            if existing_item is not None:
                existing_item.quantity += quantity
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
    """Keep the legacy REST update operation on the shared mutation service."""
    return mutate_cart_item(db, user_id, None, quantity, mode="set", item_id=item_id)


def delete_cart_item(db: Session, user_id: UUID, item_id: UUID) -> CartResponse:
    """Keep the legacy REST delete operation on the shared mutation service."""
    return mutate_cart_item(db, user_id, None, 0, mode="set", item_id=item_id)
