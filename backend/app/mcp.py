"""Expose shared Commerce services through the authenticated MCP transport."""

from collections.abc import Callable
import logging
from typing import Annotated, Literal, TypeVar
from uuid import UUID

from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field, StrictInt
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.dependencies import get_current_auth_session
from app.core.errors import AppError
from app.core.settings import get_settings
from app.schemas.commerce import (
    CartResponse,
    MenuResponse,
    OrderResponse,
    PreviewResponse,
    RestaurantSummary,
)
from app.schemas.common import ErrorResponse
from app.services.carts import mutate_cart_item, read_cart
from app.services.catalog import get_menu as get_menu_service
from app.services.catalog import search_restaurants as search_restaurants_service
from app.services.orders import cancel_order as cancel_order_service
from app.services.orders import create_preview, get_order, place_order as place_order_service

logger = logging.getLogger(__name__)
_T = TypeVar("_T")
_USER_STATE_KEY = "twiggy_mcp_user_id"


class BearerAuthMiddleware:
    """Validate every MCP HTTP request with the REST bearer-session dependency."""

    def __init__(self, app: ASGIApp, session_factory: Callable[[], Session]) -> None:
        self.app = app
        self.session_factory = session_factory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Reject unauthenticated transport requests before MCP dispatch."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        authorization_values = [
            value.decode("latin-1")
            for name, value in scope.get("headers", [])
            if name.lower() == b"authorization"
        ]
        credentials = None
        if len(authorization_values) == 1:
            scheme, separator, token = authorization_values[0].partition(" ")
            if separator:
                credentials = HTTPAuthorizationCredentials(
                    scheme=scheme,
                    credentials=token.strip(),
                )

        try:
            with self.session_factory() as db:
                try:
                    auth_session = get_current_auth_session(credentials, db)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            scope.setdefault("state", {})[_USER_STATE_KEY] = str(auth_session.user_id)
        except AppError as exc:
            response = JSONResponse(
                status_code=exc.status_code,
                content=ErrorResponse(code=exc.code, message=exc.message).model_dump(),
            )
            await response(scope, receive, send)
            return
        except SQLAlchemyError:
            response = JSONResponse(
                status_code=503,
                content=ErrorResponse(
                    code="DATABASE_UNAVAILABLE",
                    message="The database is temporarily unavailable.",
                ).model_dump(),
            )
            await response(scope, receive, send)
            return
        except Exception:
            logger.error("MCP authentication failed unexpectedly; private exception details were suppressed.")
            response = JSONResponse(
                status_code=500,
                content=ErrorResponse(
                    code="INTERNAL_ERROR",
                    message="The request could not be completed.",
                ).model_dump(),
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


class MCPPathNormalizer:
    """Let the mounted MCP app serve the exact `/mcp` path without a redirect."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Normalize the empty path produced when Starlette mounts `/mcp`."""
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            scope = dict(scope)
            scope["path"] = "/"
        await self.app(scope, receive, send)


def _request_user_id(ctx: Context) -> UUID:
    """Read the identity that the MCP HTTP middleware resolved from the bearer token."""
    request = ctx.request_context.request
    scope = getattr(request, "scope", None)
    raw_user_id = scope.get("state", {}).get(_USER_STATE_KEY) if scope is not None else None
    if raw_user_id is None:
        raise ToolError("AUTHENTICATION_REQUIRED: A valid bearer token is required.")
    try:
        return UUID(raw_user_id)
    except (TypeError, ValueError) as exc:
        raise ToolError("INVALID_SESSION: The bearer token is invalid or expired.") from exc


def _run_as_user(
    ctx: Context,
    session_factory: Callable[[], Session],
    operation: Callable[[Session, UUID], _T],
) -> _T:
    """Run one shared service in a committed request transaction for the token owner."""
    user_id = _request_user_id(ctx)
    with session_factory() as db:
        try:
            result = operation(db, user_id)
            db.commit()
            return result
        except AppError as exc:
            db.rollback()
            raise ToolError(f"{exc.code}: {exc.message}") from exc
        except SQLAlchemyError as exc:
            db.rollback()
            raise ToolError(
                "DATABASE_UNAVAILABLE: The database is temporarily unavailable; retry the request."
            ) from exc
        except Exception:
            db.rollback()
            raise


def create_mcp_server(
    session_factory: Callable[[], Session],
    *,
    lifecycle_stage_seconds: int | None = None,
) -> MCPServer:
    """Register the eight typed MCP tools backed by the existing Commerce services."""
    stage_seconds = (
        get_settings().lifecycle_stage_seconds
        if lifecycle_stage_seconds is None
        else lifecycle_stage_seconds
    )
    server = MCPServer(name="Twiggy-Genie Commerce")

    @server.tool()
    def search_restaurants(
        ctx: Context,
        cuisine: Annotated[str | None, Field(max_length=80)] = None,
        vegetarian_only: bool = False,
        min_price_inr: Annotated[StrictInt | None, Field(ge=0)] = None,
        max_price_inr: Annotated[StrictInt | None, Field(ge=0)] = None,
        min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
        max_eta_minutes: Annotated[StrictInt | None, Field(ge=0)] = None,
        spice_level: Literal["mild", "medium", "hot"] | None = None,
    ) -> list[RestaurantSummary]:
        """Search safe restaurants in the caller's profile city using optional filters."""
        if min_price_inr is not None and max_price_inr is not None and min_price_inr > max_price_inr:
            raise ToolError("INVALID_PRICE_RANGE: Minimum price must not exceed maximum price.")
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: search_restaurants_service(
                db,
                user_id,
                cuisine=cuisine,
                vegetarian_only=vegetarian_only,
                min_price_inr=min_price_inr,
                max_price_inr=max_price_inr,
                min_rating=min_rating,
                max_eta_minutes=max_eta_minutes,
                spice_level=spice_level,
            ),
        )

    @server.tool()
    def get_menu(ctx: Context, restaurant_id: Annotated[str, Field(min_length=1, max_length=32)]) -> MenuResponse:
        """Get a city-scoped menu with current availability and food-safety labels."""
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: get_menu_service(db, user_id, restaurant_id),
        )

    @server.tool()
    def add_to_cart(
        ctx: Context,
        dish_id: Annotated[str, Field(min_length=1, max_length=32)],
        quantity: Annotated[StrictInt, Field(ge=0)],
        mode: Literal["add", "set"] = "add",
        replace_dish_id: Annotated[str | None, Field(max_length=32)] = None,
        switch_restaurant: bool = False,
        expected_cart_version: Annotated[StrictInt | None, Field(ge=0)] = None,
    ) -> CartResponse:
        """Apply one validated add, exact quantity change, replacement, or approved cart switch."""
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: mutate_cart_item(
                db,
                user_id,
                dish_id,
                quantity,
                mode=mode,
                replace_dish_id=replace_dish_id,
                switch_restaurant=switch_restaurant,
                expected_cart_version=expected_cart_version,
            ),
        )

    @server.tool()
    def view_cart(ctx: Context) -> CartResponse:
        """View the caller's cart with server-calculated prices, total and ETA."""
        return _run_as_user(ctx, session_factory, read_cart)

    @server.tool()
    def preview_order(
        ctx: Context,
        order_budget_inr: Annotated[StrictInt | None, Field(ge=0)] = None,
    ) -> PreviewResponse:
        """Create a five-minute server confirmation after rechecking safety and budget."""
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: create_preview(db, user_id, order_budget_inr),
        )

    @server.tool()
    def place_order(
        ctx: Context,
        confirmation_id: UUID,
        acknowledge_high_value: bool = False,
    ) -> OrderResponse:
        """Place only from an owned, fresh, unused preview and required high-value acknowledgement."""
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: place_order_service(
                db,
                user_id,
                confirmation_id,
                acknowledge_high_value,
                stage_seconds=stage_seconds,
            ),
        )

    @server.tool()
    def track_order(ctx: Context, order_id: UUID) -> OrderResponse:
        """Track one order owned by the authenticated caller, including status events."""
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: get_order(db, user_id, order_id),
        )

    @server.tool()
    def cancel_order(ctx: Context, order_id: UUID) -> OrderResponse:
        """Cancel an owned order only while its status is PLACED or ACCEPTED."""
        return _run_as_user(
            ctx,
            session_factory,
            lambda db, user_id: cancel_order_service(db, user_id, order_id),
        )

    return server
