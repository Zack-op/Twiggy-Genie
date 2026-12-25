"""Implement account, evaluation identity, and bearer-session use cases."""

import hashlib
import secrets
from datetime import datetime, timedelta
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.errors import AppError
from app.core.settings import get_settings
from app.models import AuthSession, Cart, City, User, UserProfile
from app.policies.allergens import normalize_allergens

_PASSWORD_HASHER = PasswordHasher()
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash("not-a-real-user-password")


def hash_token(raw_token: str) -> str:
    """Hash a high-entropy bearer token before it is persisted or queried."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def normalize_email(email: str) -> str:
    """Canonicalize email identity consistently before uniqueness checks."""
    return email.strip().casefold()


def resolve_city(db: Session, city_name: str) -> City:
    """Resolve a supported city ignoring case and surrounding whitespace."""
    city = db.scalar(select(City).where(func.lower(City.name) == city_name.strip().casefold()))
    if city is None:
        raise AppError(422, "UNKNOWN_CITY", "Choose one of the six supported cities.")
    return city


def issue_session(
    db: Session,
    user: User,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Create a random opaque token and persist only its digest and expiry."""
    issued_at = now or utc_now()
    expires_at = issued_at + timedelta(hours=get_settings().auth_session_ttl_hours)
    raw_token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            id=uuid4(),
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
        )
    )
    return raw_token, expires_at


def create_identity(
    db: Session,
    *,
    email: str,
    password: str | None,
    city_name: str,
    diet: str,
    allergens: list[str],
    budget_inr: int,
    address: str | None,
    now: datetime | None = None,
) -> tuple[User, str, datetime]:
    """Atomically assemble the user, profile, empty cart, and first session."""
    city = resolve_city(db, city_name)
    normalized_email = normalize_email(email)
    user = User(
        id=uuid4(),
        email=normalized_email,
        password_hash=_PASSWORD_HASHER.hash(password) if password is not None else None,
    )
    profile = UserProfile(
        user_id=user.id,
        city_code=city.code,
        address=address.strip() if address else None,
        diet=diet,
        allergens=normalize_allergens(allergens) or [],
        budget_inr=budget_inr,
        version=1,
    )
    db.add_all((user, profile, Cart(id=uuid4(), user_id=user.id, version=1)))
    try:
        db.flush()
    except IntegrityError as exc:
        raise AppError(409, "DUPLICATE_EMAIL", "An account with this email already exists.") from exc
    token, expiry = issue_session(db, user, now)
    return user, token, expiry


def create_eval_identity(
    db: Session,
    *,
    city_name: str,
    diet: str,
    allergens: list[str],
    budget_inr: int,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Create a fresh passwordless identity for every exact evaluation request."""
    generated_email = f"eval-{uuid4().hex}@evaluation.invalid"
    _, token, expiry = create_identity(
        db,
        email=generated_email,
        password=None,
        city_name=city_name,
        diet=diet,
        allergens=allergens,
        budget_inr=budget_inr,
        address=None,
        now=now,
    )
    return token, expiry


def login(db: Session, email: str, password: str, now: datetime | None = None) -> tuple[str, datetime]:
    """Verify Argon2id credentials and issue a fresh opaque bearer session."""
    user = db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)))
    valid = False
    stored_hash = user.password_hash if user is not None and user.password_hash else _DUMMY_PASSWORD_HASH
    try:
        valid = _PASSWORD_HASHER.verify(stored_hash, password)
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        valid = False
    if not valid or user is None or not user.is_active:
        raise AppError(401, "INVALID_CREDENTIALS", "Email or password is incorrect.")
    return issue_session(db, user, now)
