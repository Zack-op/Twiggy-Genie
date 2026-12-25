"""Define typed shared contracts for identity, profiles, and public errors."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictInt

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class ErrorResponse(BaseModel):
    """Shape stable API errors without exposing internal exceptions."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class HealthResponse(BaseModel):
    """Report the successful database health probe."""

    status: Literal["ok"]


class ProfileInput(BaseModel):
    """Validate a complete profile update without trusting client identifiers."""

    model_config = ConfigDict(extra="forbid")

    city: str = Field(min_length=1, max_length=80)
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=50)
    budget: StrictInt = Field(ge=0)
    address: str | None = Field(default=None, max_length=1000)


class ProfileResponse(BaseModel):
    """Return only the authenticated user's current profile values."""

    city: str
    diet: Diet
    allergens: list[str]
    budget: int
    address: str | None
    version: int


class SignupRequest(ProfileInput):
    """Validate account credentials together with the initial profile."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=256)


class LoginRequest(BaseModel):
    """Validate credentials before issuing an opaque session token."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    """Return a bearer token once with its expiry timestamp."""

    token: str
    expires_at: datetime


class EvalTokenRequest(BaseModel):
    """Match the fixed organiser evaluation-token request contract."""

    model_config = ConfigDict(extra="forbid")

    diet: Diet
    allergens: list[str] = Field(max_length=50)
    city: str = Field(min_length=1, max_length=80)
    budget: StrictInt = Field(ge=0)


class EvalTokenResponse(BaseModel):
    """Return exactly the fresh evaluation bearer token."""

    token: str


class LogoutResponse(BaseModel):
    """Confirm revocation of the current bearer session."""

    revoked: Literal[True]
