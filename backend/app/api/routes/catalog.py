"""Expose authenticated restaurant search and menu endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db
from app.core.errors import AppError
from app.models import User
from app.schemas.commerce import MenuResponse, RestaurantSummary
from app.services.catalog import get_menu, search_restaurants

router = APIRouter(tags=["catalog"])


@router.get("/api/restaurants", response_model=list[RestaurantSummary])
def restaurant_search(
    cuisine: Annotated[str | None, Query(max_length=80)] = None,
    vegetarian_only: bool = False,
    min_price_inr: Annotated[int | None, Query(ge=0)] = None,
    max_price_inr: Annotated[int | None, Query(ge=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(ge=0)] = None,
    spice_level: Annotated[str | None, Query(pattern="^(mild|medium|hot)$")] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RestaurantSummary]:
    """Search only the caller's city and preserve all requested filter constraints."""
    if min_price_inr is not None and max_price_inr is not None and min_price_inr > max_price_inr:
        raise AppError(422, "INVALID_PRICE_RANGE", "Minimum price must not exceed maximum price.")
    return search_restaurants(
        db,
        user.id,
        cuisine=cuisine,
        vegetarian_only=vegetarian_only,
        min_price_inr=min_price_inr,
        max_price_inr=max_price_inr,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        spice_level=spice_level,
    )


@router.get("/api/restaurants/{restaurant_id}/menu", response_model=MenuResponse)
def restaurant_menu(
    restaurant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    """Return a restaurant menu only when it belongs to the user's city."""
    return get_menu(db, user.id, restaurant_id)
