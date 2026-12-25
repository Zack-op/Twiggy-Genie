"""Provide request-scoped sessions and token-derived identity."""

from collections.abc import Generator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.errors import AppError
from app.models import AuthSession, User
from app.services.identity import hash_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield one request session and commit or roll back its complete unit of work."""
    session_factory = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_current_auth_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthSession:
    """Resolve and update the active bearer session without accepting owner IDs."""
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise AppError(401, "AUTHENTICATION_REQUIRED", "A valid bearer token is required.")
    token_digest = hash_token(credentials.credentials)
    auth_session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == token_digest,
            AuthSession.expires_at > utc_now(),
            AuthSession.revoked_at.is_(None),
        )
    )
    if auth_session is None:
        raise AppError(401, "INVALID_SESSION", "The bearer token is invalid or expired.")
    user = db.get(User, auth_session.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "INVALID_SESSION", "The bearer token is invalid or expired.")
    auth_session.last_used_at = utc_now()
    auth_session.user = user
    return auth_session


def get_current_user(auth_session: AuthSession = Depends(get_current_auth_session)) -> User:
    """Expose the user resolved by the shared bearer-session dependency."""
    user = auth_session.user
    if user is None:
        raise AppError(401, "INVALID_SESSION", "The bearer token is invalid or expired.")
    return user
