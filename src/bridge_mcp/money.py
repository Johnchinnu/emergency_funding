"""Exact USD amounts as integer cents (REQ-11, spec A6)."""
from __future__ import annotations

import re
from decimal import Decimal

from .errors import VALIDATION_ERROR, AppError

MAX_CENTS = 100_000_000  # $1,000,000.00 (spec A4)
_AMOUNT_RE = re.compile(r"^\d{1,7}(\.\d{1,2})?$")


def parse_amount(value: object) -> int:
    """Parse a decimal string such as "300", "300.5" or "300.50" into cents.

    Numbers are rejected on purpose so a float never enters the system.
    """
    if not isinstance(value, str):
        raise AppError(VALIDATION_ERROR, "amount must be a decimal string such as \"300.00\"", {"field": "amount"})
    text = value.strip()
    if not _AMOUNT_RE.fullmatch(text):
        raise AppError(
            VALIDATION_ERROR,
            "amount must be a positive USD amount with at most 2 decimal places",
            {"field": "amount"},
        )
    cents = int(Decimal(text) * 100)  # exact: at most 2 decimal places
    if cents <= 0:
        raise AppError(VALIDATION_ERROR, "amount must be greater than 0", {"field": "amount"})
    if cents > MAX_CENTS:
        raise AppError(VALIDATION_ERROR, "amount must not exceed 1000000.00", {"field": "amount"})
    return cents


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"
