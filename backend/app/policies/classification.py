"""Derive safe food classes from independent source facts."""

from collections.abc import Mapping

FoodClass = str


def derive_food_class(contains_egg: bool, contains_meat_or_seafood: bool | None) -> FoodClass:
    """Return a canonical class; unknown meat facts never inherit the legacy veg flag."""
    if contains_meat_or_seafood is None:
        return "unknown"
    if contains_meat_or_seafood:
        return "non_vegetarian"
    return "egg" if contains_egg else "vegetarian"


def map_meat_or_seafood_v1(record: Mapping[str, object]) -> bool | None:
    """Map the current organiser generator flags without guessing from dish text."""
    veg = record.get("veg")
    contains_egg = record.get("contains_egg")
    if type(veg) is not bool or type(contains_egg) is not bool:
        raise ValueError("veg and contains_egg must be booleans")

    if "contains_meat_or_seafood" in record:
        explicit = record["contains_meat_or_seafood"]
        if explicit is not None and type(explicit) is not bool:
            raise ValueError("contains_meat_or_seafood must be true, false, or null")
        meat_fact = explicit
    elif veg and contains_egg:
        raise ValueError("veg=true with contains_egg=true is contradictory")
    elif veg:
        meat_fact = False
    elif contains_egg:
        meat_fact = False
    else:
        meat_fact = True

    if veg and contains_egg:
        raise ValueError("veg=true with contains_egg=true is contradictory")
    food_class = derive_food_class(contains_egg, meat_fact)
    if meat_fact is not None and veg != (food_class == "vegetarian"):
        raise ValueError("veg flag conflicts with explicit ingredient facts")
    if record.get("jain_friendly") is True and (contains_egg or meat_fact is True):
        raise ValueError("jain_friendly conflicts with egg or meat/seafood facts")
    return meat_fact
