"""Implement city-scoped restaurant search and menu safety decisions."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.errors import AppError
from app.models import Restaurant, UserProfile
from app.policies.location import haversine_distance_km, travel_minutes
from app.policies.safety import evaluate_dish
from app.schemas.commerce import MenuDishResponse, MenuResponse, RestaurantSummary


def _profile(db: Session, user_id: UUID) -> UserProfile:
    """Load the owner profile and city required for catalogue policy checks."""
    profile = db.scalar(
        select(UserProfile)
        .options(joinedload(UserProfile.city))
        .where(UserProfile.user_id == user_id)
    )
    if profile is None:
        raise AppError(404, "PROFILE_NOT_FOUND", "The authenticated user's profile was not found.")
    return profile


def search_restaurants(
    db: Session,
    user_id: UUID,
    *,
    cuisine: str | None = None,
    vegetarian_only: bool = False,
    min_price_inr: int | None = None,
    max_price_inr: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    spice_level: str | None = None,
) -> list[RestaurantSummary]:
    """Apply every requested filter to safe available dishes in the profile city."""
    profile = _profile(db, user_id)
    statement = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.city == profile.city.name)
        .order_by(Restaurant.rating.desc(), Restaurant.id)
    )
    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)
    results: list[RestaurantSummary] = []
    for restaurant in db.scalars(statement):
        if cuisine and cuisine.strip().casefold() not in {item.casefold() for item in restaurant.cuisines}:
            continue
        safe_dishes = []
        for dish in restaurant.dishes:
            safety = evaluate_dish(profile, dish)
            if not safety.allowed:
                continue
            if vegetarian_only and safety.food_classification != "vegetarian":
                continue
            if min_price_inr is not None and dish.price_inr < min_price_inr:
                continue
            if max_price_inr is not None and dish.price_inr > max_price_inr:
                continue
            if spice_level is not None and dish.spice_level != spice_level:
                continue
            safe_dishes.append(dish)
        if not safe_dishes:
            continue
        distance = haversine_distance_km(
            profile.city.lat, profile.city.lng, restaurant.lat, restaurant.lng
        )
        eta = travel_minutes(distance) + min(dish.prep_minutes for dish in safe_dishes)
        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue
        results.append(
            RestaurantSummary(
                id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                area=restaurant.area,
                cuisines=list(restaurant.cuisines),
                rating=float(restaurant.rating),
                eta_minutes=eta,
                minimum_price_inr=min(dish.price_inr for dish in safe_dishes),
            )
        )
        if len(results) == 10:
            break
    return results


def get_menu(db: Session, user_id: UUID, restaurant_id: str) -> MenuResponse:
    """Return menu rows and central safety decisions without descriptions."""
    profile = _profile(db, user_id)
    restaurant = db.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id, Restaurant.city == profile.city.name)
    )
    if restaurant is None:
        raise AppError(404, "RESTAURANT_NOT_FOUND", "The restaurant was not found in your city.")
    menu_rows: list[MenuDishResponse] = []
    for dish in sorted(restaurant.dishes, key=lambda row: (row.name.casefold(), row.id)):
        safety = evaluate_dish(profile, dish)
        menu_rows.append(
            MenuDishResponse(
                id=dish.id,
                name=dish.name,
                price_inr=dish.price_inr,
                allergens=dish.allergens,
                spice_level=dish.spice_level,
                prep_minutes=dish.prep_minutes,
                available=dish.available,
                allowed=safety.allowed,
                food_classification=safety.food_classification,
                contains_egg=safety.contains_egg,
                reason_codes=list(safety.reason_codes),
            )
        )
    return MenuResponse(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        dishes=menu_rows,
    )
