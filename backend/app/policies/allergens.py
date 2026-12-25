"""Normalize declared allergens with explicit aliases and no fuzzy matching."""

import re
from collections.abc import Iterable

_SEPARATOR_RUN = re.compile(r"[\s_-]+")
_ALIASES = {
    "peanut": "peanuts",
    "peanuts": "peanuts",
    "tree_nut": "tree_nuts",
    "tree_nuts": "tree_nuts",
}


def normalize_allergen(value: str) -> str:
    """Canonicalize case, whitespace, separators, and only explicitly known aliases."""
    if not isinstance(value, str):
        raise ValueError("allergen values must be strings")
    candidate = _SEPARATOR_RUN.sub("_", value.casefold().strip())
    return _ALIASES.get(candidate, candidate)


def normalize_allergens(values: Iterable[str] | None) -> list[str] | None:
    """Keep unknown and empty allergen data distinct while removing duplicate entries."""
    if values is None:
        return None
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        item = normalize_allergen(value)
        if item not in seen:
            normalized.append(item)
            seen.add(item)
    return normalized
