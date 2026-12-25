"""Define safe, stable application errors shared by REST routes and services."""

from dataclasses import dataclass


@dataclass(slots=True)
class AppError(Exception):
    """Carry an actionable public error without leaking database details."""

    status_code: int
    code: str
    message: str

    def __str__(self) -> str:
        """Render the safe message for logs without attaching private input data."""
        return self.message
