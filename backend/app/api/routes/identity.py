"""Expose signup, login, evaluation-token, and current-profile routes."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_auth_session, get_current_user, get_db
from app.core.clock import utc_now
from app.models import AuthSession, User
from app.schemas.common import (
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    LogoutResponse,
    ProfileInput,
    ProfileResponse,
    SignupRequest,
    TokenResponse,
)
from app.services.identity import create_eval_identity, create_identity, login
from app.services.profiles import read_profile, update_profile

router = APIRouter(tags=["identity"])


@router.post("/api/auth/signup", response_model=TokenResponse, status_code=201)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Create all initial account records within the request transaction."""
    _, token, expiry = create_identity(
        db,
        email=str(payload.email),
        password=payload.password,
        city_name=payload.city,
        diet=payload.diet,
        allergens=payload.allergens,
        budget_inr=payload.budget,
        address=payload.address,
    )
    return TokenResponse(token=token, expires_at=expiry)


@router.post("/api/auth/login", response_model=TokenResponse)
def login_route(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Issue a session only after generic-failure credential verification."""
    token, expiry = login(db, str(payload.email), payload.password)
    return TokenResponse(token=token, expires_at=expiry)


@router.post("/api/auth/logout", response_model=LogoutResponse)
def logout(
    auth_session: AuthSession = Depends(get_current_auth_session),
) -> LogoutResponse:
    """Revoke the current opaque bearer session so later requests reject it."""
    auth_session.revoked_at = utc_now()
    return LogoutResponse(revoked=True)


@router.post("/api/eval/token", response_model=EvalTokenResponse)
def evaluation_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    """Create a new evaluation account, profile, cart, and token on each call."""
    token, _ = create_eval_identity(
        db,
        city_name=payload.city,
        diet=payload.diet,
        allergens=payload.allergens,
        budget_inr=payload.budget,
    )
    return EvalTokenResponse(token=token)


@router.get("/api/me/profile", response_model=ProfileResponse)
def get_my_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ProfileResponse:
    """Read only the profile selected by bearer-token identity."""
    return read_profile(db, user.id)


@router.put("/api/me/profile", response_model=ProfileResponse)
def put_my_profile(
    payload: ProfileInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileResponse:
    """Update the caller's own profile and invalidate version-bound previews."""
    return update_profile(db, user.id, payload)
