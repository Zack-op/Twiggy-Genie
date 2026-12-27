"""Verify the Streamable HTTP adapter with the official MCP client and PostgreSQL."""

from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID

import httpx2
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select

from app.core.clock import utc_now
from app.main import create_app
from app.models import AuthSession, Dish, Order, OrderPreview, Restaurant
from app.services.identity import create_eval_identity, hash_token


@pytest.fixture
def anyio_backend() -> str:
    """Run MCP transport tests on the same asyncio backend as the ASGI app."""
    return "asyncio"


def _new_token(session_factory, *, allergens: list[str] | None = None) -> str:
    """Create one isolated evaluation identity in the dedicated test database."""
    with session_factory.begin() as db:
        token, _ = create_eval_identity(
            db,
            city_name="Bengaluru",
            diet="veg",
            allergens=allergens or [],
            budget_inr=10_000,
        )
    return token


@asynccontextmanager
async def _mcp_client(application, token: str):
    """Connect the official MCP client to the mounted ASGI endpoint."""
    async with application.router.lifespan_context(application):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=application),
            base_url="http://127.0.0.1:8000",
            headers={"Authorization": f"Bearer {token}"},
        ) as http_client:
            transport = streamable_http_client("http://127.0.0.1:8000/mcp", http_client=http_client)
            async with Client(transport) as client:
                yield client


def _assert_tool_error(result, code: str) -> None:
    """Require a deliberate MCP tool error with its stable service code."""
    assert result.is_error is True
    assert code in result.content[0].text


@pytest.mark.anyio
async def test_mcp_discovery_search_menu_and_typed_outputs(session_factory, seeded_menu) -> None:
    """Discover exactly eight tools and call search/menu over Streamable HTTP."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    token = _new_token(session_factory)
    async with _mcp_client(application, token) as client:
        discovered = await client.list_tools()
        tools = {tool.name: tool for tool in discovered.tools}
        assert set(tools) == {
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        }
        assert "cuisine" in tools["search_restaurants"].input_schema["properties"]
        assert "quantity" in tools["add_to_cart"].input_schema["properties"]
        assert {
            "dish_id",
            "quantity",
            "mode",
            "replace_dish_id",
            "switch_restaurant",
            "expected_cart_version",
        } == set(tools["add_to_cart"].input_schema["properties"])
        assert "confirmation_id" in tools["place_order"].input_schema["properties"]
        assert all(
            "user_id" not in tool.input_schema["properties"]
            and "userId" not in tool.input_schema["properties"]
            for tool in tools.values()
        )


@pytest.mark.anyio
async def test_mcp_set_remove_stale_version_and_preview_invalidation(session_factory, seeded_menu) -> None:
    """Use the extended tool for exact quantities/removal while stale previews fail closed."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    token = _new_token(session_factory)
    async with _mcp_client(application, token) as client:
        initial = await client.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        first_version = initial.structured_content["version"]
        set_two = await client.call_tool(
            "add_to_cart", {"dish_id": "test-dish", "quantity": 2, "mode": "set", "expected_cart_version": first_version}
        )
        assert set_two.structured_content["items"][0]["quantity"] == 2
        second_version = set_two.structured_content["version"]
        stale = await client.call_tool(
            "add_to_cart", {"dish_id": "test-dish", "quantity": 3, "mode": "set", "expected_cart_version": first_version}
        )
        _assert_tool_error(stale, "CART_VERSION_CONFLICT")
        unchanged = await client.call_tool("view_cart", {})
        assert unchanged.structured_content["version"] == second_version
        assert unchanged.structured_content["items"][0]["quantity"] == 2

        preview = await client.call_tool("preview_order", {"order_budget_inr": 10_000})
        update = await client.call_tool(
            "add_to_cart", {"dish_id": "test-dish", "quantity": 3, "mode": "set", "expected_cart_version": second_version}
        )
        assert update.structured_content["version"] == second_version + 1
        stale_preview = await client.call_tool(
            "place_order", {"confirmation_id": preview.structured_content["confirmation_id"], "acknowledge_high_value": True}
        )
        _assert_tool_error(stale_preview, "PREVIEW_STALE")

        current_version = update.structured_content["version"]
        removed = await client.call_tool(
            "add_to_cart", {"dish_id": "test-dish", "quantity": 0, "mode": "set", "expected_cart_version": current_version}
        )
        assert removed.structured_content["items"] == []
        assert removed.structured_content["restaurant_id"] is None
        assert removed.structured_content["version"] == current_version + 1
        invalid_add = await client.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 0})
        _assert_tool_error(invalid_add, "INVALID_QUANTITY")


@pytest.mark.anyio
async def test_mcp_replacement_and_restaurant_switch_are_atomic(session_factory, seeded_menu) -> None:
    """Validate replacement and switch candidates before any cart/version change."""
    from datetime import time
    from decimal import Decimal

    with session_factory.begin() as db:
        db.add_all(
            [
                Dish(
                    id="replacement-dish", restaurant_id="test-restaurant", name="Paneer rice",
                    price_inr=600, veg=True, contains_egg=False, contains_meat_or_seafood=False,
                    jain_friendly=True, spice_level="mild", allergens=[], prep_minutes=12, available=True,
                ),
                Restaurant(
                    id="other-restaurant", name="Other Kitchen", city="Bengaluru", area="East",
                    cuisines=["Indian"], rating=Decimal("4.4"), lat=12.98, lng=77.60,
                    opens_at=time(0, 0), closes_at=time(23, 59), description="test fixture",
                ),
                Dish(
                    id="other-dish", restaurant_id="other-restaurant", name="Rice plate",
                    price_inr=700, veg=True, contains_egg=False, contains_meat_or_seafood=False,
                    jain_friendly=True, spice_level="mild", allergens=[], prep_minutes=15, available=True,
                ),
            ]
        )
    application = create_app(session_factory, start_lifecycle_worker=False)
    token = _new_token(session_factory)
    async with _mcp_client(application, token) as client:
        original = await client.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        original_version = original.structured_content["version"]
        with session_factory.begin() as db:
            db.get(Dish, "replacement-dish").available = False
        failed_replacement = await client.call_tool(
            "add_to_cart", {"dish_id": "replacement-dish", "quantity": 2, "replace_dish_id": "test-dish", "expected_cart_version": original_version}
        )
        _assert_tool_error(failed_replacement, "DISH_UNAVAILABLE")
        unchanged = await client.call_tool("view_cart", {})
        assert unchanged.structured_content["version"] == original_version
        assert [item["dish_id"] for item in unchanged.structured_content["items"]] == ["test-dish"]

        with session_factory.begin() as db:
            db.get(Dish, "replacement-dish").available = True
        replaced = await client.call_tool(
            "add_to_cart", {"dish_id": "replacement-dish", "quantity": 2, "replace_dish_id": "test-dish", "expected_cart_version": original_version}
        )
        assert replaced.structured_content["version"] == original_version + 1
        assert [(item["dish_id"], item["quantity"]) for item in replaced.structured_content["items"]] == [("replacement-dish", 2)]

        replacement_version = replaced.structured_content["version"]
        with session_factory.begin() as db:
            db.get(Dish, "other-dish").available = False
        unavailable_switch = await client.call_tool(
            "add_to_cart", {"dish_id": "other-dish", "quantity": 1, "switch_restaurant": True, "expected_cart_version": replacement_version}
        )
        _assert_tool_error(unavailable_switch, "DISH_UNAVAILABLE")
        unchanged_after_unavailable_switch = await client.call_tool("view_cart", {})
        assert unchanged_after_unavailable_switch.structured_content["version"] == replacement_version
        assert [(item["dish_id"], item["quantity"]) for item in unchanged_after_unavailable_switch.structured_content["items"]] == [("replacement-dish", 2)]

        with session_factory.begin() as db:
            db.get(Dish, "other-dish").available = True
        stale_switch = await client.call_tool(
            "add_to_cart", {"dish_id": "other-dish", "quantity": 1, "switch_restaurant": True, "expected_cart_version": original_version}
        )
        _assert_tool_error(stale_switch, "CART_VERSION_CONFLICT")
        failed_switch = await client.call_tool(
            "add_to_cart", {"dish_id": "other-dish", "quantity": 1, "switch_restaurant": True, "expected_cart_version": replacement_version}
        )
        assert failed_switch.is_error is False
        switched = failed_switch.structured_content
        assert switched["restaurant_id"] == "other-restaurant"
        assert switched["version"] == replacement_version + 1
        assert [(item["dish_id"], item["quantity"]) for item in switched["items"]] == [("other-dish", 1)]

        search = await client.call_tool("search_restaurants", {"cuisine": "indian"})
        assert search.is_error is False
        assert search.structured_content["result"][0]["id"] == "test-restaurant"
        menu = await client.call_tool("get_menu", {"restaurant_id": "test-restaurant"})
        assert menu.is_error is False
        assert menu.structured_content["restaurant_id"] == "test-restaurant"
        assert menu.structured_content["dishes"][0]["allowed"] is True
        assert "description" not in menu.structured_content


@pytest.mark.anyio
async def test_mcp_rejects_missing_invalid_expired_and_revoked_bearers(session_factory) -> None:
    """Reject each invalid bearer at the HTTP transport boundary before MCP dispatch."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    expired = _new_token(session_factory)
    revoked = _new_token(session_factory)
    with session_factory.begin() as db:
        expired_session = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(expired)))
        revoked_session = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(revoked)))
        assert expired_session is not None and revoked_session is not None
        expired_session.expires_at = utc_now() - timedelta(seconds=1)
        revoked_session.revoked_at = utc_now()

    initialize_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "twiggy-test", "version": "1"},
        },
    }
    async with application.router.lifespan_context(application):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=application),
            base_url="http://127.0.0.1:8000",
        ) as http_client:
            missing = await http_client.post("/mcp", json=initialize_body)
            invalid = await http_client.post(
                "/mcp", json=initialize_body, headers={"Authorization": "Bearer invalid-token"}
            )
            expired_response = await http_client.post(
                "/mcp", json=initialize_body, headers={"Authorization": f"Bearer {expired}"}
            )
            revoked_response = await http_client.post(
                "/mcp", json=initialize_body, headers={"Authorization": f"Bearer {revoked}"}
            )
    assert [response.status_code for response in (missing, invalid, expired_response, revoked_response)] == [
        401,
        401,
        401,
        401,
    ]
    assert missing.json()["code"] == "AUTHENTICATION_REQUIRED"
    assert invalid.json()["code"] == "INVALID_SESSION"


@pytest.mark.anyio
async def test_mcp_cart_budget_preview_acknowledgement_and_order(session_factory, seeded_menu) -> None:
    """Enforce cart, budget, confirmation and high-value rules in MCP calls."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    token = _new_token(session_factory)
    async with _mcp_client(application, token) as client:
        added = await client.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        assert added.is_error is False
        assert added.structured_content["total_inr"] == 2001

        too_low = await client.call_tool("preview_order", {"order_budget_inr": 2000})
        _assert_tool_error(too_low, "OVER_BUDGET")
        preview = await client.call_tool("preview_order", {})
        assert preview.is_error is False
        preview_data = preview.structured_content
        assert preview_data["requires_high_value_ack"] is True
        confirmation_id = preview_data["confirmation_id"]

        without_ack = await client.call_tool(
            "place_order", {"confirmation_id": confirmation_id, "acknowledge_high_value": False}
        )
        _assert_tool_error(without_ack, "HIGH_VALUE_ACK_REQUIRED")
        placed = await client.call_tool(
            "place_order", {"confirmation_id": confirmation_id, "acknowledge_high_value": True}
        )
        assert placed.is_error is False
        assert placed.structured_content["status"] == "PLACED"
        assert placed.structured_content["total_inr"] == 2001
        assert placed.structured_content["items"][0]["unit_price_inr"] == 2001

        cart = await client.call_tool("view_cart", {})
        assert cart.structured_content["items"] == []
        replay = await client.call_tool(
            "place_order", {"confirmation_id": confirmation_id, "acknowledge_high_value": True}
        )
        _assert_tool_error(replay, "CONFIRMATION_USED")


@pytest.mark.anyio
async def test_mcp_confirmation_ownership_expiry_and_stale_cart(session_factory, seeded_menu) -> None:
    """Keep previews private, time-limited, and bound to the current cart version."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    other_application = create_app(session_factory, start_lifecycle_worker=False)
    owner_token = _new_token(session_factory)
    other_token = _new_token(session_factory)
    async with _mcp_client(application, owner_token) as owner:
        await owner.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        first_preview = await owner.call_tool("preview_order", {"order_budget_inr": 10_000})
        confirmation_id = first_preview.structured_content["confirmation_id"]

        async with _mcp_client(other_application, other_token) as other:
            foreign = await other.call_tool(
                "place_order", {"confirmation_id": confirmation_id, "acknowledge_high_value": True}
            )
            _assert_tool_error(foreign, "CONFIRMATION_NOT_FOUND")

        await owner.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        stale = await owner.call_tool(
            "place_order", {"confirmation_id": confirmation_id, "acknowledge_high_value": True}
        )
        _assert_tool_error(stale, "PREVIEW_STALE")

        second_preview = await owner.call_tool("preview_order", {"order_budget_inr": 10_000})
        second_id = UUID(second_preview.structured_content["confirmation_id"])
        with session_factory.begin() as db:
            row = db.get(OrderPreview, second_id)
            assert row is not None
            row.created_at = utc_now() - timedelta(minutes=6)
            row.expires_at = utc_now() - timedelta(seconds=1)
        expired = await owner.call_tool(
            "place_order", {"confirmation_id": str(second_id), "acknowledge_high_value": True}
        )
        _assert_tool_error(expired, "CONFIRMATION_EXPIRED")


@pytest.mark.anyio
async def test_mcp_safety_and_input_validation_refusals(session_factory, seeded_menu) -> None:
    """Keep central safety decisions and typed quantity validation on the MCP path."""
    del seeded_menu
    with session_factory.begin() as db:
        db.add(
            Dish(
                id="unsafe-meat-dish",
                restaurant_id="test-restaurant",
                name="Meat bowl",
                price_inr=500,
                veg=False,
                contains_egg=False,
                contains_meat_or_seafood=True,
                jain_friendly=False,
                spice_level="medium",
                allergens=[],
                prep_minutes=15,
                available=True,
            )
        )
    application = create_app(session_factory, start_lifecycle_worker=False)
    token = _new_token(session_factory)
    async with _mcp_client(application, token) as client:
        bad_quantity = await client.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 0})
        assert bad_quantity.is_error is True
        unsafe = await client.call_tool("add_to_cart", {"dish_id": "unsafe-meat-dish", "quantity": 1})
        _assert_tool_error(unsafe, "DIET_MISMATCH")
        menu = await client.call_tool("get_menu", {"restaurant_id": "test-restaurant"})
        assert menu.structured_content["dishes"]
        assert all("description" not in dish for dish in menu.structured_content["dishes"])


@pytest.mark.anyio
async def test_mcp_order_isolation_tracking_and_cancellation(session_factory, seeded_menu) -> None:
    """Use token-derived order ownership for tracking and permitted cancellation."""
    application = create_app(session_factory, start_lifecycle_worker=False)
    other_application = create_app(session_factory, start_lifecycle_worker=False)
    owner_token = _new_token(session_factory)
    other_token = _new_token(session_factory)
    async with _mcp_client(application, owner_token) as owner:
        await owner.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        preview = await owner.call_tool("preview_order", {"order_budget_inr": 10_000})
        placed = await owner.call_tool(
            "place_order",
            {"confirmation_id": preview.structured_content["confirmation_id"], "acknowledge_high_value": True},
        )
        order_id = placed.structured_content["id"]
        tracked = await owner.call_tool("track_order", {"order_id": order_id})
        assert tracked.structured_content["status"] == "PLACED"
        assert tracked.structured_content["events"][0]["sequence"] == 1

        async with _mcp_client(other_application, other_token) as other:
            foreign_track = await other.call_tool("track_order", {"order_id": order_id})
            _assert_tool_error(foreign_track, "ORDER_NOT_FOUND")
            foreign_cancel = await other.call_tool("cancel_order", {"order_id": order_id})
            _assert_tool_error(foreign_cancel, "ORDER_NOT_FOUND")
            own_cart = await other.call_tool("view_cart", {})
            assert own_cart.structured_content["items"] == []

        cancelled = await owner.call_tool("cancel_order", {"order_id": order_id})
        assert cancelled.structured_content["status"] == "CANCELLED"
        assert cancelled.structured_content["events"][-1]["sequence"] == 2
        with session_factory() as db:
            assert db.scalar(select(Order).where(Order.id == UUID(order_id))).status == "CANCELLED"


@pytest.mark.anyio
async def test_mcp_concurrent_placement_consumes_confirmation_once(session_factory, seeded_menu) -> None:
    """Serialize concurrent calls sharing a confirmation through the order service lock."""
    import asyncio

    application = create_app(session_factory, start_lifecycle_worker=False)
    token = _new_token(session_factory)
    async with _mcp_client(application, token) as client:
        await client.call_tool("add_to_cart", {"dish_id": "test-dish", "quantity": 1})
        preview = await client.call_tool("preview_order", {"order_budget_inr": 10_000})
        confirmation_id = preview.structured_content["confirmation_id"]
        results = await asyncio.gather(
            *[
                client.call_tool(
                    "place_order",
                    {"confirmation_id": confirmation_id, "acknowledge_high_value": True},
                )
                for _ in range(2)
            ]
        )
        assert sum(not result.is_error for result in results) == 1
        assert sum(result.is_error for result in results) == 1
        with session_factory() as db:
            assert db.scalar(select(func.count()).select_from(Order)) == 1
