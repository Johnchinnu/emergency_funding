"""Typed business errors (spec §4 Errors)."""
from __future__ import annotations

from typing import Any

UNAUTHENTICATED = "UNAUTHENTICATED"
FORBIDDEN = "FORBIDDEN"
NOT_FOUND = "NOT_FOUND"
VALIDATION_ERROR = "VALIDATION_ERROR"
INVALID_TRANSITION = "INVALID_TRANSITION"
INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
BUSY = "BUSY"
INTERNAL = "INTERNAL"


class AppError(Exception):
    """An anticipated failure. Raising it inside a transaction rolls the transaction back."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}
