"""Implement authenticated profile reads and versioned updates."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.errors import AppError
from app.models import UserProfile
from app.policies.allergens import normalize_allergens
from app.schemas.common import ProfileInput, ProfileResponse
from app.services.identity import resolve_city


def read_profile(db: Session, user_id: UUID) -> ProfileResponse:
    """Return the profile belonging to one already-authenticated user."""
    profile = db.scalar(
        select(UserProfile).options(joinedload(UserProfile.city)).where(UserProfile.user_id == user_id)
    )
    if profile is None:
        raise AppError(404, "PROFILE_NOT_FOUND", "The authenticated user's profile was not found.")
    return ProfileResponse(
        city=profile.city.name,
        diet=profile.diet,
        allergens=list(profile.allergens),
        budget=profile.budget_inr,
        address=profile.address,
        version=profile.version,
    )


def update_profile(db: Session, user_id: UUID, values: ProfileInput) -> ProfileResponse:
    """Update validated profile facts under a row lock and invalidate old previews."""
    profile = db.scalar(
        select(UserProfile)
        .options(joinedload(UserProfile.city))
        .where(UserProfile.user_id == user_id)
        .with_for_update(of=UserProfile)
    )
    if profile is None:
        raise AppError(404, "PROFILE_NOT_FOUND", "The authenticated user's profile was not found.")
    city = resolve_city(db, values.city)
    profile.city_code = city.code
    profile.city = city
    profile.diet = values.diet
    profile.allergens = normalize_allergens(values.allergens) or []
    profile.budget_inr = values.budget
    profile.address = values.address.strip() if values.address else None
    profile.version += 1
    return read_profile(db, user_id)
