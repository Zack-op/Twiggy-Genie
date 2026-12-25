"""Expose authenticated current-cart reads and mutations."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db
from app.models import User
from app.schemas.commerce import AddCartItemRequest, CartResponse, UpdateCartItemRequest
from app.services.carts import add_cart_item, delete_cart_item, read_cart, update_cart_item

router = APIRouter(tags=["cart"])


@router.get("/api/cart", response_model=CartResponse)
def get_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> CartResponse:
    """Read the authenticated user's current cart and calculated total."""
    return read_cart(db, user.id)


@router.post("/api/cart/items", response_model=CartResponse, status_code=200)
def post_cart_item(
    payload: AddCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Add a database-priced dish after ownership, safety, and hours checks."""
    return add_cart_item(db, user.id, payload.dish_id, payload.quantity)


@router.patch("/api/cart/items/{item_id}", response_model=CartResponse)
def patch_cart_item(
    item_id: UUID,
    payload: UpdateCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Replace an owned line quantity without trusting client prices."""
    return update_cart_item(db, user.id, item_id, payload.quantity)


@router.delete("/api/cart/items/{item_id}", response_model=CartResponse)
def remove_cart_item(
    item_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Remove an owned cart line and return the remaining server-calculated cart."""
    return delete_cart_item(db, user.id, item_id)
