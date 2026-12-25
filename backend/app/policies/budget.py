"""Apply integer INR budgets without mutating a user's profile preference."""

from app.core.errors import AppError


def effective_budget(profile_budget: int, order_budget: int | None) -> int:
    """Use an explicit per-order budget when present and otherwise retain the profile default."""
    return profile_budget if order_budget is None else order_budget


def check_budget(total_inr: int, budget_inr: int) -> None:
    """Reject an over-budget checkout with values that help the user choose a next step."""
    if total_inr > budget_inr:
        raise AppError(
            409,
            "OVER_BUDGET",
            f"The cart total is ₹{total_inr}, above the ₹{budget_inr} budget. Ask whether to raise this order's budget or remove items.",
        )
