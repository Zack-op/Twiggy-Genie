"""Expose authenticated preview, placement, tracking, and cancellation routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db
from app.core.settings import get_settings
from app.models import User
from app.schemas.commerce import (
    OrderListResponse,
    OrderResponse,
    PlaceOrderRequest,
    PreviewRequest,
    PreviewResponse,
)
from app.services.orders import cancel_order, create_preview, get_order, list_orders, place_order

router = APIRouter(tags=["orders"])


@router.post("/api/orders/preview", response_model=PreviewResponse)
def preview(
    payload: PreviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PreviewResponse:
    """Create a user-bound five-minute summary from authoritative cart data."""
    return create_preview(db, user.id, payload.order_budget_inr)


@router.post("/api/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def place(
    payload: PlaceOrderRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    """Place only from a valid server preview and required high-value acknowledgement."""
    return place_order(
        db,
        user.id,
        payload.confirmation_id if payload is not None else None,
        payload.acknowledge_high_value if payload is not None else False,
        stage_seconds=get_settings().lifecycle_stage_seconds,
    )


@router.get("/api/orders", response_model=OrderListResponse)
def orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> OrderListResponse:
    """List only orders owned by the authenticated user."""
    return list_orders(db, user.id)


@router.get("/api/orders/{order_id}", response_model=OrderResponse)
def order_details(
    order_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    """Return an owned order and its persisted status-event history."""
    return get_order(db, user.id, order_id)


@router.post("/api/orders/{order_id}/cancel", response_model=OrderResponse)
def cancel(
    order_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    """Cancel an owned order only while it remains PLACED or ACCEPTED."""
    return cancel_order(db, user.id, order_id)
