"""REQ-11 / AC-12: exact cent parsing."""
import pytest

from bridge_mcp.errors import AppError
from bridge_mcp.money import format_cents, parse_amount


@pytest.mark.parametrize(
    "text,cents",
    [("300", 30000), ("300.5", 30050), ("300.50", 30050), ("0.01", 1), (" 12.34 ", 1234), ("1000000.00", 100_000_000)],
)
def test_parse_valid(text, cents):
    assert parse_amount(text) == cents


@pytest.mark.parametrize(
    "value",
    ["0", "0.00", "-5", "1.005", "abc", "1e3", "", " ", "1,000", "1000000.01", "$5", ".5", "5.", 300.0, 300, None, True],
)
def test_parse_invalid(value):
    with pytest.raises(AppError) as info:
        parse_amount(value)
    assert info.value.code == "VALIDATION_ERROR"


def test_no_float_drift():
    # 0.1 + 0.2 style errors cannot happen in cents
    assert parse_amount("0.10") + parse_amount("0.20") == parse_amount("0.30")


@pytest.mark.parametrize("cents,text", [(0, "0.00"), (1, "0.01"), (30050, "300.50"), (100_000_000, "1000000.00")])
def test_format(cents, text):
    assert format_cents(cents) == text
