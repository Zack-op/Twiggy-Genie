"""Load validated application settings from the environment and root .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Hold typed runtime settings so services share one configuration source."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(alias="DATABASE_URL")
    auth_session_ttl_hours: int = Field(default=24, ge=1, le=24 * 365)
    lifecycle_stage_seconds: int = Field(default=30, ge=1, le=86_400)
    lifecycle_poll_seconds: float = Field(default=1.0, gt=0, le=60)
    mcp_allowed_hosts: list[str] = Field(
        default_factory=lambda: ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    )
    mcp_allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:*",
            "http://localhost:*",
            "http://[::1]:*",
        ]
    )

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Require a PostgreSQL URL so unsupported database behavior fails early."""
        if not value.startswith(("postgresql://", "postgresql+psycopg2://")):
            raise ValueError("DATABASE_URL must use PostgreSQL")
        return value

    @field_validator("mcp_allowed_hosts", "mcp_allowed_origins")
    @classmethod
    def validate_mcp_allowlist(cls, value: list[str]) -> list[str]:
        """Require explicit non-empty host and origin allowlist entries."""
        normalized = [entry.strip() for entry in value]
        if not normalized or any(not entry for entry in normalized):
            raise ValueError("MCP host and origin allowlists must contain non-empty entries")
        return normalized


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cache validated settings so all application components use the same values."""
    return Settings()
