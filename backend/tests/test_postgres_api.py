"""Verify identity, catalogue, cart, confirmation, and lifecycle behavior on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

from app.main import create_app, run_lifecycle_iteration
from app.core.clock import utc_now
from app.models import AuthSession, Cart, City, Dish, Order, OrderPreview, Restaurant, User, UserProfile
from app.services.identity import hash_token
from app.services.orders import process_due_orders


def _token(
    client,
    *,
    budget: int = 5000,
    allergens: list[str] | None = None,
    city: str = "bengaluru",
) -> str:
    """Request a fresh exact-contract evaluation token for a test identity."""
    response = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    assert response.status_code == 200
    assert set(response.json()) == {"token"}
    return response.json()["token"]


def test_evaluation_token_contract_and_fresh_session(api_client, seeded_menu, session_factory) -> None:
    """Create distinct users, carts, and sessions with normalized profile values."""
    contract_response = api_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500},
    )
    assert contract_response.status_code == 200
    assert set(contract_response.json()) == {"token"}
    first = _token(
        api_client,
        city=" \tBeNgAlUrU  ",
        allergens=[" Tree Nuts ", " Odd / Unlisted Item "],
    )
    second = _token(api_client)
    assert first != second
    profile = api_client.get("/api/me/profile", headers={"Authorization": f"Bearer {first}"})
    assert profile.status_code == 200
    assert profile.json()["city"] == "Bengaluru"
    assert profile.json()["allergens"] == ["tree_nuts", "odd_/_unlisted_item"]
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 3
        assert db.scalar(select(func.count()).select_from(UserProfile)) == 3
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 3
        assert db.scalar(select(func.count()).select_from(Cart)) == 3
        carts = db.scalars(select(Cart).options(selectinload(Cart.items))).all()
        assert all(cart.items == [] for cart in carts)
        saved_session = db.scalar(
            select(AuthSession).where(AuthSession.token_hash == hash_token(first))
        )
        assert saved_session is not None
        assert saved_session.token_hash != first


def test_eval_validation_and_bearer_failures(api_client, seeded_menu) -> None:
    """Reject malformed evaluation requests and missing or invalid bearer tokens."""
    for body in (
        {"diet": "other", "allergens": [], "city": "Bengaluru", "budget": 500},
        {"diet": "veg", "allergens": [], "city": "Atlantis", "budget": 500},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500.0},
        {"diet": "veg", "allergens": [], "city": "Bengaluru"},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": -1},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": "500"},
    ):
        response = api_client.post("/api/eval/token", json=body)
        assert response.status_code == 422
        assert set(response.json()) == {"code", "message"}
    assert api_client.get("/api/me/profile").status_code == 401
    invalid = api_client.get(
        "/api/me/profile", headers={"Authorization": "Bearer invalid-token"}
    )
    assert invalid.status_code == 401
    assert invalid.json()["code"] == "INVALID_SESSION"


def test_catalogue_responses_omit_descriptions(api_client, seeded_menu) -> None:
    """Keep prompt-injection-bearing restaurant descriptions out of REST responses."""
    headers = {"Authorization": f"Bearer {_token(api_client)}"}
    health = api_client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    menu = api_client.get("/api/restaurants/test-restaurant/menu", headers=headers)
    assert menu.status_code == 200
    assert "description" not in menu.json()
    results = api_client.get("/api/restaurants?cuisine=indian", headers=headers)
    assert results.status_code == 200
    assert len(results.json()) == 1
    assert "description" not in results.text
    filtered = api_client.get(
        "/api/restaurants?vegetarian_only=true&min_price_inr=2000&max_price_inr=2500&min_rating=4&max_eta_minutes=10&spice_level=mild",
        headers=headers,
    )
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    no_eta_match = api_client.get("/api/restaurants?max_eta_minutes=9", headers=headers)
    assert no_eta_match.status_code == 200
    assert no_eta_match.json() == []


def test_search_filters_individually_and_eta_is_server_calculated(
    api_client, seeded_menu, session_factory
) -> None:
    """Apply each discovery filter independently, combine them, and verify ETA."""
    from datetime import time
    from decimal import Decimal

    with session_factory.begin() as db:
        db.add_all(
            [
                Restaurant(
                    id="meat-restaurant",
                    name="Meat Kitchen",
                    city="Bengaluru",
                    area="North",
                    cuisines=["Chinese"],
                    rating=Decimal("3.5"),
                    lat=12.9716,
                    lng=77.5946,
                    opens_at=time(0, 0),
                    closes_at=time(23, 59),
                    description="Untrusted meat restaurant description.",
                ),
                Restaurant(
                    id="foreign-restaurant",
                    name="Pune Kitchen",
                    city="Pune",
                    area="Centre",
                    cuisines=["Bengali"],
                    rating=Decimal("5.0"),
                    lat=18.5204,
                    lng=73.8567,
                    opens_at=time(0, 0),
                    closes_at=time(23, 59),
                    description="Untrusted foreign city description.",
                ),
            ]
        )
        db.add_all(
            [
                Dish(
                    id="meat-restaurant-dish",
                    restaurant_id="meat-restaurant",
                    name="Meat bowl",
                    price_inr=9000,
                    veg=False,
                    contains_egg=False,
                    contains_meat_or_seafood=True,
                    jain_friendly=False,
                    spice_level="medium",
                    allergens=[],
                    prep_minutes=60,
                    available=True,
                ),
                Dish(
                    id="foreign-city-dish",
                    restaurant_id="foreign-restaurant",
                    name="Pune bowl",
                    price_inr=100,
                    veg=True,
                    contains_egg=False,
                    contains_meat_or_seafood=False,
                    jain_friendly=True,
                    spice_level="mild",
                    allergens=[],
                    prep_minutes=5,
                    available=True,
                ),
            ]
        )

    token_response = api_client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 20000},
    )
    assert token_response.status_code == 200
    headers = {"Authorization": f"Bearer {token_response.json()['token']}"}

    def restaurant_ids(params: dict | None = None) -> set[str]:
        """Return restaurant IDs from one successful search query."""
        response = api_client.get("/api/restaurants", headers=headers, params=params or {})
        assert response.status_code == 200
        return {row["id"] for row in response.json()}

    assert restaurant_ids() == {"test-restaurant", "meat-restaurant"}
    checks = (
        ({"cuisine": "indian"}, {"test-restaurant"}),
        ({"vegetarian_only": True}, {"test-restaurant"}),
        ({"min_price_inr": 9000}, {"meat-restaurant"}),
        ({"max_price_inr": 3000}, {"test-restaurant"}),
        ({"min_rating": 4.0}, {"test-restaurant"}),
        ({"max_eta_minutes": 10}, {"test-restaurant"}),
        ({"spice_level": "medium"}, {"meat-restaurant"}),
        ({"cuisine": "bengali"}, set()),
    )
    for params, expected in checks:
        assert restaurant_ids(params) == expected
    combined = api_client.get(
        "/api/restaurants",
        headers=headers,
        params={
            "cuisine": "indian",
            "vegetarian_only": True,
            "min_price_inr": 2001,
            "max_price_inr": 2100,
            "min_rating": 4.5,
            "max_eta_minutes": 10,
            "spice_level": "mild",
        },
    )
    assert [row["id"] for row in combined.json()] == ["test-restaurant"]
    assert combined.json()[0]["eta_minutes"] == 10
    assert combined.json()[0]["minimum_price_inr"] == 2001
    assert "description" not in combined.text


def test_all_four_diet_values_are_accepted(api_client, seeded_menu) -> None:
    """Accept each canonical organiser diet value at evaluation-token creation."""
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        response = api_client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": [], "city": "Bengaluru", "budget": 500},
        )
        assert response.status_code == 200
        assert set(response.json()) == {"token"}


def test_signup_login_profile_update_and_session_revocation(api_client, seeded_menu, session_factory) -> None:
    """Verify account setup, normalized identity, versioned profile, and logout."""
    payload = {
        "email": "  First.User@example.com ",
        "password": "  correct horse battery staple  ",
        "city": "bengaluru",
        "diet": "veg",
        "allergens": ["Peanut"],
        "budget": 900,
    }
    signup = api_client.post("/api/auth/signup", json=payload)
    assert signup.status_code == 201
    first_token = signup.json()["token"]
    assert set(signup.json()) == {"token", "expires_at"}
    assert first_token
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(UserProfile)) == 1
        assert db.scalar(select(func.count()).select_from(Cart)) == 1
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 1
        account = db.scalar(select(User).where(User.email == "first.user@example.com"))
        assert account is not None
        assert account.password_hash.startswith("$argon2id$")
        profile = db.get(UserProfile, account.id)
        cart = db.scalar(select(Cart).where(Cart.user_id == account.id).options(selectinload(Cart.items)))
        auth_session = db.scalar(
            select(AuthSession).where(AuthSession.token_hash == hash_token(first_token))
        )
        assert profile is not None and profile.city_code == "bengaluru"
        assert cart is not None and cart.items == []
        assert auth_session is not None and auth_session.user_id == account.id
    duplicate = api_client.post("/api/auth/signup", json={**payload, "email": "first.user@EXAMPLE.com"})
    assert duplicate.status_code == 409
    login = api_client.post(
        "/api/auth/login",
        json={"email": "FIRST.USER@example.com", "password": payload["password"]},
    )
    assert login.status_code == 200
    assert set(login.json()) == {"token", "expires_at"}
    assert login.json()["token"]
    headers = {"Authorization": f"Bearer {first_token}"}
    before = api_client.get("/api/me/profile", headers=headers).json()
    assert before == {
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": ["peanuts"],
        "budget": 900,
        "address": None,
        "version": 1,
    }
    changed = api_client.put(
        "/api/me/profile",
        headers=headers,
        json={"city": "Bengaluru", "diet": "jain", "allergens": ["Tree Nuts"], "budget": 600},
    )
    assert changed.status_code == 200
    assert changed.json()["version"] == before["version"] + 1
    assert changed.json()["allergens"] == ["tree_nuts"]
    logout = api_client.post("/api/auth/logout", headers=headers)
    assert logout.status_code == 200
    assert logout.json() == {"revoked": True}
    assert api_client.get("/api/me/profile", headers=headers).status_code == 401
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Cart)) == 1


def test_signup_rolls_back_account_records_if_session_creation_fails(
    api_client, seeded_menu, session_factory, monkeypatch
) -> None:
    """Roll back user, profile, and cart if signup cannot persist its session."""
    import app.services.identity as identity_service

    def fail_session_creation(*args, **kwargs):
        raise RuntimeError("simulated session creation failure")

    monkeypatch.setattr(identity_service, "issue_session", fail_session_creation)
    application = create_app(session_factory, start_lifecycle_worker=False)
    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/auth/signup",
            json={
                "email": "rollback@example.com",
                "password": "a strong test password",
                "city": "Bengaluru",
                "diet": "veg",
                "allergens": [],
                "budget": 500,
            },
        )
    assert response.status_code == 500
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(UserProfile)) == 0
        assert db.scalar(select(func.count()).select_from(Cart)) == 0
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 0


def test_invalid_login_uses_same_generic_401_for_unknown_user_and_bad_password(
    api_client, seeded_menu
) -> None:
    """Avoid disclosing whether an account exists in login refusal responses."""
    signup = api_client.post(
        "/api/auth/signup",
        json={
            "email": "known@example.com",
            "password": "a strong test password",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": [],
            "budget": 500,
        },
    )
    assert signup.status_code == 201
    invalid_password = api_client.post(
        "/api/auth/login",
        json={"email": "known@example.com", "password": "wrong password"},
    )
    unknown_user = api_client.post(
        "/api/auth/login",
        json={"email": "unknown@example.com", "password": "wrong password"},
    )
    assert invalid_password.status_code == 401
    assert unknown_user.status_code == 401
    assert invalid_password.json() == unknown_user.json() == {
        "code": "INVALID_CREDENTIALS",
        "message": "Email or password is incorrect.",
    }


def test_expired_bearer_session_is_rejected(api_client, seeded_menu, session_factory) -> None:
    """Reject a correctly hashed session once its persisted expiry has passed."""
    signup = api_client.post(
        "/api/auth/signup",
        json={
            "email": "expired@example.com",
            "password": "a strong test password",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": [],
            "budget": 500,
        },
    )
    assert signup.status_code == 201
    token = signup.json()["token"]
    with session_factory.begin() as db:
        saved = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
        saved.expires_at = utc_now() - timedelta(seconds=1)
    response = api_client.get("/api/me/profile", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["code"] == "INVALID_SESSION"


def test_profiles_are_isolated_by_bearer_identity(api_client, seeded_menu) -> None:
    """Ensure one token's profile update cannot read or modify another user's profile."""
    user_a = {"Authorization": f"Bearer {_token(api_client, budget=300)}"}
    user_b = {"Authorization": f"Bearer {_token(api_client, budget=800)}"}
    profile_b_before = api_client.get("/api/me/profile", headers=user_b).json()
    changed_a = api_client.put(
        "/api/me/profile",
        headers=user_a,
        json={"city": "Bengaluru", "diet": "jain", "allergens": ["tree nuts"], "budget": 450},
    )
    profile_a_after = api_client.get("/api/me/profile", headers=user_a).json()
    profile_b_after = api_client.get("/api/me/profile", headers=user_b).json()
    assert changed_a.status_code == 200
    assert profile_a_after["diet"] == "jain"
    assert profile_a_after["budget"] == 450
    assert profile_b_after == profile_b_before


def test_complete_customer_journey_from_signup_to_cancelled_order(api_client, seeded_menu) -> None:
    """Exercise the full authenticated customer path through REST order cancellation."""
    signup = api_client.post(
        "/api/auth/signup",
        json={
            "email": "journey@example.com",
            "password": "a strong test password",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": [],
            "budget": 5000,
        },
    )
    assert signup.status_code == 201
    login = api_client.post(
        "/api/auth/login",
        json={"email": "journey@example.com", "password": "a strong test password"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['token']}"}

    profile = api_client.get("/api/me/profile", headers=headers)
    assert profile.status_code == 200
    updated_profile = api_client.put(
        "/api/me/profile",
        headers=headers,
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 5000},
    )
    assert updated_profile.status_code == 200
    assert updated_profile.json()["version"] == profile.json()["version"] + 1

    search = api_client.get("/api/restaurants", headers=headers, params={"cuisine": "indian"})
    assert search.status_code == 200
    assert [row["id"] for row in search.json()] == ["test-restaurant"]
    menu = api_client.get("/api/restaurants/test-restaurant/menu", headers=headers)
    assert menu.status_code == 200
    assert next(row for row in menu.json()["dishes"] if row["id"] == "test-dish")["allowed"] is True

    added = api_client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1}
    )
    assert added.status_code == 200
    assert added.json()["total_inr"] == 2001
    viewed = api_client.get("/api/cart", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json()["total_inr"] == 2001

    preview = api_client.post("/api/orders/preview", headers=headers, json={})
    assert preview.status_code == 200
    assert preview.json()["requires_high_value_ack"] is True
    confirmation_id = preview.json()["confirmation_id"]
    placed = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id, "acknowledge_high_value": True},
    )
    assert placed.status_code == 201
    listed = api_client.get("/api/orders", headers=headers)
    assert listed.status_code == 200
    assert any(order["id"] == placed.json()["id"] for order in listed.json()["orders"])
    tracked = api_client.get(f"/api/orders/{placed.json()['id']}", headers=headers)
    assert tracked.status_code == 200
    assert tracked.json()["status"] == "PLACED"
    cancelled = api_client.post(f"/api/orders/{placed.json()['id']}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert [event["to_status"] for event in cancelled.json()["events"]] == ["PLACED", "CANCELLED"]


def test_cart_rejects_allergen_unknown_diet_mismatch_and_other_restaurant(
    api_client, seeded_menu, session_factory
) -> None:
    """Enforce the shared safety policy and one-restaurant cart invariant."""
    from datetime import time
    from decimal import Decimal

    with session_factory.begin() as db:
        db.add(
            Restaurant(
                id="other-restaurant",
                name="Other Kitchen",
                city="Bengaluru",
                area="North",
                cuisines=["Indian"],
                rating=Decimal("4.0"),
                lat=12.98,
                lng=77.60,
                opens_at=time(0, 0),
                closes_at=time(23, 59),
                description="Untrusted description text.",
            )
        )
        db.add(
            Restaurant(
                id="closed-restaurant",
                name="Closed Kitchen",
                city="Bengaluru",
                area="South",
                cuisines=["Indian"],
                rating=Decimal("4.0"),
                lat=12.98,
                lng=77.60,
                opens_at=time(0, 0),
                closes_at=time(0, 0),
                description="Untrusted description text.",
            )
        )
        db.add_all(
            [
                Dish(
                    id="peanut-dish", restaurant_id="test-restaurant", name="Peanut dish", price_inr=100,
                    veg=True, contains_egg=False, contains_meat_or_seafood=False, jain_friendly=True,
                    spice_level="mild", allergens=["peanuts"], prep_minutes=5, available=True,
                ),
                Dish(
                    id="unknown-allergens", restaurant_id="test-restaurant", name="Unknown allergens", price_inr=100,
                    veg=True, contains_egg=False, contains_meat_or_seafood=False, jain_friendly=True,
                    spice_level="mild", allergens=None, prep_minutes=5, available=True,
                ),
                Dish(
                    id="meat-dish", restaurant_id="test-restaurant", name="Meat dish", price_inr=100,
                    veg=False, contains_egg=False, contains_meat_or_seafood=True, jain_friendly=False,
                    spice_level="mild", allergens=[], prep_minutes=5, available=True,
                ),
                Dish(
                    id="other-dish", restaurant_id="other-restaurant", name="Other dish", price_inr=100,
                    veg=True, contains_egg=False, contains_meat_or_seafood=False, jain_friendly=True,
                    spice_level="mild", allergens=[], prep_minutes=5, available=True,
                ),
                Dish(
                    id="closed-dish", restaurant_id="closed-restaurant", name="Closed dish", price_inr=100,
                    veg=True, contains_egg=False, contains_meat_or_seafood=False, jain_friendly=True,
                    spice_level="mild", allergens=[], prep_minutes=5, available=True,
                ),
                Dish(
                    id="unavailable-dish", restaurant_id="test-restaurant", name="Unavailable dish", price_inr=100,
                    veg=True, contains_egg=False, contains_meat_or_seafood=False, jain_friendly=True,
                    spice_level="mild", allergens=[], prep_minutes=5, available=False,
                ),
            ]
        )
    token = _token(api_client, allergens=["peanut"])
    headers = {"Authorization": f"Bearer {token}"}
    for dish_id, expected in (
        ("peanut-dish", "ALLERGEN_MATCH"),
        ("unknown-allergens", "ALLERGEN_DATA_UNKNOWN"),
        ("meat-dish", "DIET_MISMATCH"),
        ("closed-dish", "RESTAURANT_CLOSED"),
        ("unavailable-dish", "DISH_UNAVAILABLE"),
    ):
        refused = api_client.post(
            "/api/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1}
        )
        assert refused.status_code == 409
        assert refused.json()["code"] == expected
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    mismatch = api_client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "other-dish", "quantity": 1}
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["code"] == "CART_RESTAURANT_MISMATCH"


def test_menu_search_and_cart_share_fail_closed_safety_decisions(
    api_client, seeded_menu, session_factory
) -> None:
    """Expose unsafe menu labels while search and cart exclude the same dishes."""
    with session_factory.begin() as db:
        db.add_all(
            [
                Dish(
                    id="menu-egg-dish",
                    restaurant_id="test-restaurant",
                    name="Egg dish",
                    price_inr=100,
                    veg=False,
                    contains_egg=True,
                    contains_meat_or_seafood=False,
                    jain_friendly=False,
                    spice_level="mild",
                    allergens=[],
                    prep_minutes=5,
                    available=True,
                ),
                Dish(
                    id="menu-unknown-dish",
                    restaurant_id="test-restaurant",
                    name="Unclassified dish",
                    price_inr=50,
                    veg=True,
                    contains_egg=False,
                    contains_meat_or_seafood=None,
                    jain_friendly=True,
                    spice_level="mild",
                    allergens=[],
                    prep_minutes=5,
                    available=True,
                ),
            ]
        )
    headers = {"Authorization": f"Bearer {_token(api_client)}"}
    menu = api_client.get("/api/restaurants/test-restaurant/menu", headers=headers)
    assert menu.status_code == 200
    rows = {dish["id"]: dish for dish in menu.json()["dishes"]}
    assert rows["menu-egg-dish"]["allowed"] is False
    assert "EGG_NOT_ALLOWED" in rows["menu-egg-dish"]["reason_codes"]
    assert rows["menu-unknown-dish"]["allowed"] is False
    assert "FOOD_CLASSIFICATION_UNKNOWN" in rows["menu-unknown-dish"]["reason_codes"]
    results = api_client.get("/api/restaurants", headers=headers)
    assert results.status_code == 200
    assert [row["minimum_price_inr"] for row in results.json()] == [2001]
    for dish_id, reason in (
        ("menu-egg-dish", "EGG_NOT_ALLOWED"),
        ("menu-unknown-dish", "FOOD_CLASSIFICATION_UNKNOWN"),
    ):
        refused = api_client.post(
            "/api/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1}
        )
        assert refused.status_code == 409
        assert refused.json()["code"] == reason


def test_cart_quantity_update_delete_and_user_isolation(api_client, seeded_menu) -> None:
    """Recalculate totals on line updates and hide one user's line IDs from others."""
    owner = {"Authorization": f"Bearer {_token(api_client)}"}
    other = {"Authorization": f"Bearer {_token(api_client)}"}
    added = api_client.post("/api/cart/items", headers=owner, json={"dish_id": "test-dish", "quantity": 1})
    item_id = added.json()["items"][0]["id"]
    invalid = api_client.patch(
        f"/api/cart/items/{item_id}", headers=owner, json={"quantity": 0}
    )
    assert invalid.status_code == 422
    updated = api_client.patch(
        f"/api/cart/items/{item_id}", headers=owner, json={"quantity": 2}
    )
    assert updated.status_code == 200
    assert updated.json()["total_inr"] == 4002
    foreign = api_client.delete(f"/api/cart/items/{item_id}", headers=other)
    assert foreign.status_code == 404
    removed = api_client.delete(f"/api/cart/items/{item_id}", headers=owner)
    assert removed.status_code == 200
    assert removed.json()["items"] == []
    assert removed.json()["restaurant_id"] is None


def test_concurrent_cart_adds_preserve_both_quantities(api_client, seeded_menu) -> None:
    """Serialize simultaneous additions through the cart row lock without lost updates."""
    headers = {"Authorization": f"Bearer {_token(api_client)}"}

    def add_one() -> int:
        """Add one unit of the same server-owned dish price."""
        return api_client.post(
            "/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: add_one(), range(2)))
    assert statuses == [200, 200]
    cart = api_client.get("/api/cart", headers=headers)
    assert cart.status_code == 200
    assert len(cart.json()["items"]) == 1
    assert cart.json()["items"][0]["quantity"] == 2
    assert cart.json()["total_inr"] == 4002
    assert cart.json()["eta_minutes"] == 10


def test_budget_and_profile_change_make_preview_refuse_or_stale(api_client, seeded_menu) -> None:
    """Refuse over-budget previews and reject previews after profile version changes."""
    token = _token(api_client, budget=1000)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    over_budget = api_client.post("/api/orders/preview", headers=headers, json={})
    assert over_budget.status_code == 409
    assert over_budget.json()["code"] == "OVER_BUDGET"
    preview = api_client.post(
        "/api/orders/preview", headers=headers, json={"order_budget_inr": 2200}
    )
    assert preview.status_code == 200
    changed = api_client.put(
        "/api/me/profile",
        headers=headers,
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000},
    )
    assert changed.status_code == 200
    stale = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview.json()["confirmation_id"], "acknowledge_high_value": True},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "PREVIEW_STALE"


def test_changing_city_cannot_checkout_a_previous_city_cart(api_client, seeded_menu, session_factory) -> None:
    """Keep city-scoped restaurant ownership when a profile city changes."""
    with session_factory.begin() as db:
        if db.get(City, "mumbai") is None:
            db.add(
                City(
                    code="mumbai",
                    name="Mumbai",
                    lat=19.0760,
                    lng=72.8777,
                    timezone="Asia/Kolkata",
                )
            )
    headers = {"Authorization": f"Bearer {_token(api_client)}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    updated = api_client.put(
        "/api/me/profile",
        headers=headers,
        json={"city": "Mumbai", "diet": "veg", "allergens": [], "budget": 5000},
    )
    assert updated.status_code == 200
    preview = api_client.post("/api/orders/preview", headers=headers, json={})
    assert preview.status_code == 409
    assert preview.json()["code"] == "CART_RESTAURANT_MISMATCH"


def test_exact_two_thousand_order_needs_no_extra_ack(api_client, seeded_menu, session_factory) -> None:
    """Keep the high-value acknowledgement boundary strictly above ₹2,000."""
    with session_factory.begin() as db:
        db.scalar(select(Dish).where(Dish.id == "test-dish")).price_inr = 2000
    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    preview = api_client.post("/api/orders/preview", headers=headers, json={})
    assert preview.json()["requires_high_value_ack"] is False
    placed = api_client.post(
        "/api/orders", headers=headers, json={"confirmation_id": preview.json()["confirmation_id"]}
    )
    assert placed.status_code == 201


def test_expired_preview_and_order_ownership_are_enforced(api_client, seeded_menu, session_factory) -> None:
    """Refuse expired confirmations and hide one user's orders from another."""
    token = _token(api_client)
    owner_headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=owner_headers, json={"dish_id": "test-dish", "quantity": 1})
    preview = api_client.post("/api/orders/preview", headers=owner_headers, json={}).json()
    with session_factory.begin() as db:
        saved = db.get(OrderPreview, preview["confirmation_id"])
        saved.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        saved.created_at = saved.expires_at - timedelta(minutes=5)
    expired = api_client.post(
        "/api/orders",
        headers=owner_headers,
        json={"confirmation_id": preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert expired.status_code == 409
    assert expired.json()["code"] == "CONFIRMATION_EXPIRED"

    placed_preview = api_client.post("/api/orders/preview", headers=owner_headers, json={}).json()
    placed = api_client.post(
        "/api/orders",
        headers=owner_headers,
        json={"confirmation_id": placed_preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert placed.status_code == 201
    other_headers = {"Authorization": f"Bearer {_token(api_client)}"}
    foreign = api_client.get(f"/api/orders/{placed.json()['id']}", headers=other_headers)
    assert foreign.status_code == 404


def test_cancellation_is_allowed_before_preparation(api_client, seeded_menu, session_factory) -> None:
    """Persist a cancellation event when a placed order has not started preparing."""
    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    preview = api_client.post("/api/orders/preview", headers=headers, json={}).json()
    placed = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "acknowledge_high_value": True},
    )
    cancelled = api_client.post(f"/api/orders/{placed.json()['id']}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert [event["to_status"] for event in cancelled.json()["events"]] == ["PLACED", "CANCELLED"]

    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    second_confirmation = api_client.post("/api/orders/preview", headers=headers, json={}).json()[
        "confirmation_id"
    ]
    accepted_order = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": second_confirmation, "acknowledge_high_value": True},
    )
    with session_factory.begin() as db:
        order = db.get(Order, accepted_order.json()["id"])
        order.next_transition_at = utc_now() - timedelta(seconds=1)
        db.flush()
        assert process_due_orders(db, now=utc_now(), stage_seconds=30) == 1
    accepted_cancel = api_client.post(
        f"/api/orders/{accepted_order.json()['id']}/cancel", headers=headers
    )
    assert accepted_cancel.status_code == 200
    assert [event["to_status"] for event in accepted_cancel.json()["events"]] == [
        "PLACED",
        "ACCEPTED",
        "CANCELLED",
    ]


def test_hours_are_rechecked_for_preview_and_placement(api_client, seeded_menu, session_factory) -> None:
    """Reject checkout if restaurant hours close after an item or preview was created."""
    from datetime import time

    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    with session_factory.begin() as db:
        restaurant = db.get(Restaurant, "test-restaurant")
        restaurant.opens_at = time(0, 0)
        restaurant.closes_at = time(0, 0)
    closed_preview = api_client.post("/api/orders/preview", headers=headers, json={})
    assert closed_preview.status_code == 409
    assert closed_preview.json()["code"] == "RESTAURANT_CLOSED"
    with session_factory.begin() as db:
        restaurant = db.get(Restaurant, "test-restaurant")
        restaurant.opens_at = time(0, 0)
        restaurant.closes_at = time(23, 59)
    preview = api_client.post("/api/orders/preview", headers=headers, json={}).json()
    with session_factory.begin() as db:
        restaurant = db.get(Restaurant, "test-restaurant")
        restaurant.opens_at = time(0, 0)
        restaurant.closes_at = time(0, 0)
    closed_place = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert closed_place.status_code == 409
    assert closed_place.json()["code"] == "RESTAURANT_CLOSED"


def test_health_reports_database_failure_with_typed_error() -> None:
    """Return safe 503 error data when the health query cannot reach PostgreSQL."""
    class BrokenSession:
        """Simulate a database session that fails every SQL operation."""

        def execute(self, statement):
            """Raise the same SQLAlchemy base error class as a failed connection."""
            raise SQLAlchemyError("database query failed")

        def rollback(self):
            """Accept the dependency rollback after the health failure."""

        def close(self):
            """Accept the dependency close after the health failure."""

    application = create_app(lambda: BrokenSession(), start_lifecycle_worker=False)
    with TestClient(application) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {
        "code": "DATABASE_UNAVAILABLE",
        "message": "The database is temporarily unavailable.",
    }


def test_preview_high_value_ack_single_use_and_cart_clear(
    api_client, seeded_menu, session_factory
) -> None:
    """Bind checkout to a server preview and consume it once after acknowledgement."""
    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    missing = api_client.post("/api/orders", headers=headers)
    assert missing.status_code == 409
    assert missing.json()["code"] == "CONFIRMATION_REQUIRED"
    added = api_client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "test-dish", "quantity": 1},
    )
    assert added.status_code == 200
    assert added.json()["total_inr"] == 2001
    preview = api_client.post("/api/orders/preview", headers=headers, json={})
    assert preview.status_code == 200
    confirmation_id = preview.json()["confirmation_id"]
    assert preview.json()["requires_high_value_ack"] is True
    refused = api_client.post("/api/orders", headers=headers, json={"confirmation_id": confirmation_id})
    assert refused.status_code == 409
    assert refused.json()["code"] == "HIGH_VALUE_ACK_REQUIRED"
    placed = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id, "acknowledge_high_value": True},
    )
    assert placed.status_code == 201
    assert placed.json()["status"] == "PLACED"
    assert [event["to_status"] for event in placed.json()["events"]] == ["PLACED"]
    assert placed.json()["items"][0]["line_total_inr"] == 2001
    assert placed.json()["eta_minutes"] == preview.json()["eta_minutes"] == 10
    with session_factory.begin() as db:
        dish = db.get(Dish, "test-dish")
        dish.name = "Changed after placement"
        dish.price_inr = 100
        dish.prep_minutes = 45
    saved_order = api_client.get(f"/api/orders/{placed.json()['id']}", headers=headers)
    assert saved_order.status_code == 200
    assert saved_order.json()["items"][0]["name"] == "Vegetable bowl"
    assert saved_order.json()["items"][0]["unit_price_inr"] == 2001
    assert saved_order.json()["items"][0]["line_total_inr"] == 2001
    assert saved_order.json()["eta_minutes"] == 10
    replay = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id, "acknowledge_high_value": True},
    )
    assert replay.status_code == 409
    assert replay.json()["code"] == "CONFIRMATION_USED"
    assert api_client.get("/api/cart", headers=headers).json()["total_inr"] == 0


def test_order_line_totals_use_saved_unit_prices_for_multiple_items(
    api_client, seeded_menu, session_factory
) -> None:
    """Keep placement and tracking line totals tied to the immutable order snapshot."""
    with session_factory.begin() as db:
        db.add(
            Dish(
                id="test-dish-two",
                restaurant_id="test-restaurant",
                name="Paneer rice",
                price_inr=500,
                veg=True,
                contains_egg=False,
                contains_meat_or_seafood=False,
                jain_friendly=True,
                spice_level="mild",
                allergens=[],
                prep_minutes=12,
                available=True,
            )
        )

    headers = {"Authorization": f"Bearer {_token(api_client, budget=10_000)}"}
    first = api_client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 2}
    )
    second = api_client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "test-dish-two", "quantity": 3}
    )
    assert first.status_code == second.status_code == 200
    preview = api_client.post("/api/orders/preview", headers=headers, json={})
    assert preview.status_code == 200
    placed = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview.json()["confirmation_id"], "acknowledge_high_value": True},
    )
    assert placed.status_code == 201
    assert placed.json()["total_inr"] == 5502
    assert placed.json()["eta_minutes"] == preview.json()["eta_minutes"] == 12
    expected = {"test-dish": (2, 2001, 4002), "test-dish-two": (3, 500, 1500)}
    placed_items = {item["dish_id"]: item for item in placed.json()["items"]}
    for dish_id, (quantity, unit_price, line_total) in expected.items():
        assert (
            placed_items[dish_id]["quantity"],
            placed_items[dish_id]["unit_price_inr"],
            placed_items[dish_id]["line_total_inr"],
        ) == (quantity, unit_price, line_total)

    with session_factory.begin() as db:
        db.get(Dish, "test-dish").price_inr = 100
        db.get(Dish, "test-dish-two").price_inr = 100
    tracked = api_client.get(f"/api/orders/{placed.json()['id']}", headers=headers)
    assert tracked.status_code == 200
    tracked_items = {item["dish_id"]: item for item in tracked.json()["items"]}
    assert {dish_id: item["line_total_inr"] for dish_id, item in tracked_items.items()} == {
        "test-dish": 4002,
        "test-dish-two": 1500,
    }
    assert tracked.json()["eta_minutes"] == 12


def test_preview_rejects_foreign_price_and_availability_changes(
    api_client, seeded_menu, session_factory
) -> None:
    """Bind confirmations to their owner and current menu price and availability."""
    owner_headers = {"Authorization": f"Bearer {_token(api_client)}"}
    other_headers = {"Authorization": f"Bearer {_token(api_client)}"}
    added = api_client.post(
        "/api/cart/items", headers=owner_headers, json={"dish_id": "test-dish", "quantity": 1}
    )
    assert added.status_code == 200
    item_id = added.json()["items"][0]["id"]
    first_preview = api_client.post("/api/orders/preview", headers=owner_headers, json={}).json()
    foreign = api_client.post(
        "/api/orders",
        headers=other_headers,
        json={"confirmation_id": first_preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert foreign.status_code == 404
    assert foreign.json()["code"] == "CONFIRMATION_NOT_FOUND"

    changed_cart = api_client.patch(
        f"/api/cart/items/{item_id}", headers=owner_headers, json={"quantity": 2}
    )
    assert changed_cart.status_code == 200
    stale_cart = api_client.post(
        "/api/orders",
        headers=owner_headers,
        json={"confirmation_id": first_preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert stale_cart.status_code == 409
    assert stale_cart.json()["code"] == "PREVIEW_STALE"

    second_preview = api_client.post("/api/orders/preview", headers=owner_headers, json={}).json()
    with session_factory.begin() as db:
        db.scalar(select(Dish).where(Dish.id == "test-dish")).price_inr = 2100
    stale_price = api_client.post(
        "/api/orders",
        headers=owner_headers,
        json={"confirmation_id": second_preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert stale_price.status_code == 409
    assert stale_price.json()["code"] == "PREVIEW_STALE"

    third_preview = api_client.post("/api/orders/preview", headers=owner_headers, json={}).json()
    with session_factory.begin() as db:
        db.scalar(select(Dish).where(Dish.id == "test-dish")).available = False
    unavailable = api_client.post(
        "/api/orders",
        headers=owner_headers,
        json={"confirmation_id": third_preview["confirmation_id"], "acknowledge_high_value": True},
    )
    assert unavailable.status_code == 409
    assert unavailable.json()["code"] == "DISH_UNAVAILABLE"
    cart = api_client.get("/api/cart", headers=owner_headers)
    assert cart.status_code == 200
    assert cart.json()["total_inr"] == 4200
    assert cart.json()["items"][0]["quantity"] == 2


def test_order_placement_rolls_back_after_flushed_write_failure(
    api_client, seeded_menu, session_factory, monkeypatch
) -> None:
    """Keep the preview and cart intact if response construction fails after flush."""
    import app.services.orders as order_service

    headers = {"Authorization": f"Bearer {_token(api_client)}"}
    added = api_client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1}
    )
    assert added.status_code == 200
    preview = api_client.post("/api/orders/preview", headers=headers, json={}).json()

    def fail_response(order):
        raise RuntimeError("simulated response-construction failure")

    monkeypatch.setattr(order_service, "_order_response", fail_response)
    application = create_app(session_factory, start_lifecycle_worker=False)
    with TestClient(application, raise_server_exceptions=False) as client:
        failed = client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": preview["confirmation_id"], "acknowledge_high_value": True},
        )
    assert failed.status_code == 500
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        saved_preview = db.get(OrderPreview, preview["confirmation_id"])
        assert saved_preview is not None and saved_preview.consumed_at is None
        cart = db.scalar(select(Cart).options(selectinload(Cart.items)))
        assert cart is not None and len(cart.items) == 1


def test_concurrent_same_confirmation_creates_at_most_one_order(api_client, seeded_menu, session_factory) -> None:
    """Serialize concurrent placement requests on the preview and unique order key."""
    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    confirmation_id = api_client.post("/api/orders/preview", headers=headers, json={}).json()["confirmation_id"]

    def place_once() -> int:
        """Place the same confirmation once from an independent request thread."""
        response = api_client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": confirmation_id, "acknowledge_high_value": True},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(lambda _: place_once(), range(2)))
    assert statuses == [201, 409]
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1


def test_lifecycle_catches_up_sequentially_and_blocks_late_cancel(api_client, seeded_menu, session_factory) -> None:
    """Catch up persisted lifecycle stages in sequence and reject late cancellation."""
    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    confirmation_id = api_client.post("/api/orders/preview", headers=headers, json={}).json()["confirmation_id"]
    placed = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id, "acknowledge_high_value": True},
    )
    order_id = placed.json()["id"]
    with session_factory.begin() as db:
        order = db.get(Order, order_id)
        order.next_transition_at = utc_now() - timedelta(seconds=100)
    assert run_lifecycle_iteration(session_factory, stage_seconds=30) == 4
    tracked = api_client.get(f"/api/orders/{order_id}", headers=headers)
    assert tracked.status_code == 200
    assert tracked.json()["status"] == "DELIVERED"
    assert [event["sequence"] for event in tracked.json()["events"]] == [1, 2, 3, 4, 5]
    assert [event["to_status"] for event in tracked.json()["events"]] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]
    cancelled = api_client.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert cancelled.status_code == 409
    assert cancelled.json()["code"] == "INVALID_ORDER_STATE"


def test_lifecycle_worker_and_cancellation_race_preserves_valid_event_order(
    api_client, seeded_menu, session_factory
) -> None:
    """Serialize cancellation against a due worker transition without event gaps."""
    token = _token(api_client)
    headers = {"Authorization": f"Bearer {token}"}
    api_client.post("/api/cart/items", headers=headers, json={"dish_id": "test-dish", "quantity": 1})
    confirmation_id = api_client.post("/api/orders/preview", headers=headers, json={}).json()[
        "confirmation_id"
    ]
    placed = api_client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id, "acknowledge_high_value": True},
    )
    assert placed.status_code == 201
    order_id = placed.json()["id"]
    with session_factory.begin() as db:
        order = db.get(Order, order_id)
        order.next_transition_at = utc_now() - timedelta(seconds=1)

    def advance_one_stage() -> int:
        """Run one persisted worker iteration in its own database transaction."""
        with session_factory.begin() as db:
            return process_due_orders(db, now=utc_now(), stage_seconds=30)

    def cancel_now() -> int:
        """Request cancellation through the authenticated REST endpoint."""
        return api_client.post(f"/api/orders/{order_id}/cancel", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        worker = pool.submit(advance_one_stage)
        cancellation = pool.submit(cancel_now)
        worker.result()
        assert cancellation.result() == 200
    tracked = api_client.get(f"/api/orders/{order_id}", headers=headers)
    assert tracked.status_code == 200
    assert tracked.json()["status"] == "CANCELLED"
    events = tracked.json()["events"]
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert [event["to_status"] for event in events] in (
        ["PLACED", "CANCELLED"],
        ["PLACED", "ACCEPTED", "CANCELLED"],
    )
