"""Make one deterministic, fail-closed dish decision for every commerce flow."""

from dataclasses import dataclass
from typing import Protocol

from app.policies.allergens import normalize_allergens
from app.policies.classification import derive_food_class


class ProfileFacts(Protocol):
    """Describe only the profile facts needed for a pure safety decision."""

    diet: str
    allergens: list[str]


class DishFacts(Protocol):
    """Describe only the persisted dish facts needed for a pure safety decision."""

    veg: bool
    contains_egg: bool
    contains_meat_or_seafood: bool | None
    jain_friendly: bool
    allergens: list[str] | None
    available: bool


@dataclass(frozen=True, slots=True)
class DishSafety:
    """Carry the computed class, egg fact, allow decision, and stable reasons."""

    allowed: bool
    food_classification: str
    contains_egg: bool
    reason_codes: tuple[str, ...]


def evaluate_dish(profile: ProfileFacts, dish: DishFacts) -> DishSafety:
    """Evaluate known ingredient and allergen facts without database or HTTP access."""
    egg = bool(getattr(dish, "contains_egg"))
    meat = getattr(dish, "contains_meat_or_seafood", None)
    food_class = derive_food_class(egg, meat)
    reasons: list[str] = []

    veg = bool(getattr(dish, "veg"))
    jain_friendly = bool(getattr(dish, "jain_friendly"))
    if (meat is not None and veg != (food_class == "vegetarian")) or (veg and egg):
        reasons.append("FOOD_CLASSIFICATION_CONFLICT")
    if jain_friendly and (egg or meat is True):
        reasons.append("FOOD_CLASSIFICATION_CONFLICT")
    if food_class == "unknown":
        reasons.append("FOOD_CLASSIFICATION_UNKNOWN")

    diet = str(getattr(profile, "diet"))
    allowed_by_diet = {
        "veg": {"vegetarian"},
        "jain": {"vegetarian"},
        "eggetarian": {"vegetarian", "egg"},
        "nonveg": {"vegetarian", "egg", "non_vegetarian"},
    }
    if food_class != "unknown" and food_class not in allowed_by_diet.get(diet, set()):
        if food_class == "egg" and diet in {"veg", "jain"}:
            reasons.append("EGG_NOT_ALLOWED")
        else:
            reasons.append("DIET_MISMATCH")
    if diet == "jain" and not jain_friendly and food_class == "vegetarian":
        reasons.append("JAIN_NOT_FRIENDLY")
    if diet == "jain" and egg:
        reasons.append("EGG_NOT_ALLOWED")

    user_allergens = normalize_allergens(getattr(profile, "allergens", [])) or []
    dish_allergens = normalize_allergens(getattr(dish, "allergens", None))
    user_set = set(user_allergens)
    if user_set and dish_allergens is None:
        reasons.append("ALLERGEN_DATA_UNKNOWN")
    elif user_set.intersection(dish_allergens or []):
        reasons.append("ALLERGEN_MATCH")
    if not bool(getattr(dish, "available")):
        reasons.append("DISH_UNAVAILABLE")

    stable_reasons = tuple(dict.fromkeys(reasons))
    return DishSafety(not stable_reasons, food_class, egg, stable_reasons)
