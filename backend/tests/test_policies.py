"""Exercise the pure food, allergen, budget, ETA, and time policies."""

from datetime import datetime, time, timezone
from types import SimpleNamespace

import pytest

from app.policies.allergens import normalize_allergen, normalize_allergens
from app.policies.budget import check_budget, effective_budget
from app.policies.classification import derive_food_class, map_meat_or_seafood_v1
from app.core.errors import AppError
from app.policies.location import haversine_distance_km, travel_minutes
from app.policies.opening_hours import is_restaurant_open
from app.policies.safety import evaluate_dish


def test_allergen_normalization_preserves_unknown_and_empty_values() -> None:
    """Keep unknown dish data distinct from a known empty allergen list."""
    assert normalize_allergens(None) is None
    assert normalize_allergens([]) == []
    assert normalize_allergen(" Peanut ") == "peanuts"
    assert normalize_allergen("Tree Nuts") == "tree_nuts"
    assert normalize_allergen("Odd / Unlisted Item") == "odd_/_unlisted_item"


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ({"veg": True, "contains_egg": False}, False),
        ({"veg": False, "contains_egg": True}, False),
        ({"veg": False, "contains_egg": False}, True),
        ({"veg": False, "contains_egg": False, "contains_meat_or_seafood": None}, None),
    ],
)
def test_versioned_food_mapping_uses_explicit_flags(record: dict, expected: bool | None) -> None:
    """Map source flags without inferring ingredients from text."""
    assert map_meat_or_seafood_v1(record) is expected


def test_versioned_food_mapping_rejects_conflicting_facts() -> None:
    """Reject contradictory vegetarian and ingredient source facts."""
    with pytest.raises(ValueError):
        map_meat_or_seafood_v1({"veg": True, "contains_egg": True})
    with pytest.raises(ValueError):
        map_meat_or_seafood_v1(
            {"veg": True, "contains_egg": False, "contains_meat_or_seafood": True}
        )


def test_classification_derivation_fails_closed_for_unknown_meat_fact() -> None:
    """Keep unresolved ingredient data unknown regardless of legacy labels."""
    assert derive_food_class(False, None) == "unknown"
    assert derive_food_class(True, False) == "egg"
    assert derive_food_class(False, True) == "non_vegetarian"


def test_safety_policy_combines_diet_and_unknown_allergen_reasons() -> None:
    """Block both prohibited egg and unknown allergen data for declared allergies."""
    profile = SimpleNamespace(diet="veg", allergens=["peanut"])
    dish = SimpleNamespace(
        veg=False,
        contains_egg=True,
        contains_meat_or_seafood=False,
        jain_friendly=False,
        allergens=None,
        available=True,
    )
    result = evaluate_dish(profile, dish)
    assert result.allowed is False
    assert result.food_classification == "egg"
    assert "EGG_NOT_ALLOWED" in result.reason_codes
    assert "ALLERGEN_DATA_UNKNOWN" in result.reason_codes


def test_safety_policy_allows_empty_known_allergens_and_safe_vegetarian_dish() -> None:
    """Allow known-safe vegetarian food while preserving an empty allergen array."""
    profile = SimpleNamespace(diet="jain", allergens=[])
    dish = SimpleNamespace(
        veg=True,
        contains_egg=False,
        contains_meat_or_seafood=False,
        jain_friendly=True,
        allergens=[],
        available=True,
    )
    result = evaluate_dish(profile, dish)
    assert result.allowed is True
    assert result.food_classification == "vegetarian"
    assert result.reason_codes == ()


def test_safety_policy_rejects_conflicting_legacy_vegetarian_flag() -> None:
    """Never allow a legacy veg label to override a known egg fact."""
    profile = SimpleNamespace(diet="nonveg", allergens=[])
    dish = SimpleNamespace(
        veg=True,
        contains_egg=True,
        contains_meat_or_seafood=False,
        jain_friendly=False,
        allergens=[],
        available=True,
    )
    result = evaluate_dish(profile, dish)
    assert result.allowed is False
    assert "FOOD_CLASSIFICATION_CONFLICT" in result.reason_codes


@pytest.mark.parametrize(
    ("diet", "egg", "meat", "jain_friendly", "available", "allowed", "reason"),
    [
        ("veg", False, False, False, True, True, None),
        ("veg", True, False, False, True, False, "EGG_NOT_ALLOWED"),
        ("jain", False, False, True, True, True, None),
        ("jain", False, False, False, True, False, "JAIN_NOT_FRIENDLY"),
        ("jain", True, False, True, True, False, "FOOD_CLASSIFICATION_CONFLICT"),
        ("eggetarian", True, False, False, True, True, None),
        ("eggetarian", False, True, False, True, False, "DIET_MISMATCH"),
        ("nonveg", False, True, False, True, True, None),
        ("nonveg", False, None, False, True, False, "FOOD_CLASSIFICATION_UNKNOWN"),
        ("nonveg", False, False, False, False, False, "DISH_UNAVAILABLE"),
    ],
)
def test_safety_policy_diet_permissions_unknown_facts_and_availability(
    diet: str,
    egg: bool,
    meat: bool | None,
    jain_friendly: bool,
    available: bool,
    allowed: bool,
    reason: str | None,
) -> None:
    """Enforce every diet class, Jain limits, unresolved facts, and availability."""
    profile = SimpleNamespace(diet=diet, allergens=[])
    dish = SimpleNamespace(
        veg=not egg and meat is not True,
        contains_egg=egg,
        contains_meat_or_seafood=meat,
        jain_friendly=jain_friendly,
        allergens=[],
        available=available,
    )
    result = evaluate_dish(profile, dish)
    assert result.allowed is allowed
    if reason is None:
        assert result.reason_codes == ()
    else:
        assert reason in result.reason_codes


def test_opening_hours_boundaries_short_overnight_and_all_day() -> None:
    """Honor local opening boundaries, unusual short windows, and 24-hour marker."""
    at_open = datetime(2026, 1, 1, 21, 30, tzinfo=timezone.utc)
    at_close = datetime(2026, 1, 1, 22, 30, tzinfo=timezone.utc)
    overnight_open = datetime(2026, 1, 1, 17, 30, tzinfo=timezone.utc)
    assert is_restaurant_open(time(3, 0), time(3, 5), at_open) is True
    assert is_restaurant_open(time(3, 0), time(3, 5), at_close) is False
    assert is_restaurant_open(time(22, 0), time(3, 0), overnight_open) is True
    assert is_restaurant_open(time(22, 0), time(3, 0), at_open) is False
    assert is_restaurant_open(
        time(0, 0), time(23, 59), datetime(2026, 1, 1, 18, 29, 30, tzinfo=timezone.utc)
    ) is True
    assert is_restaurant_open(time(5, 0), time(5, 0), at_open) is False


def test_budget_and_eta_use_whole_rupee_and_rounded_up_minutes() -> None:
    """Use explicit per-order budgets and Haversine travel rounded upward."""
    assert effective_budget(500, None) == 500
    assert effective_budget(500, 300) == 300
    check_budget(2000, 2000)
    with pytest.raises(AppError):
        check_budget(2001, 2000)
    assert travel_minutes(1) == 3
    assert haversine_distance_km(0, 0, 0, 1) == pytest.approx(111.2, rel=0.01)
