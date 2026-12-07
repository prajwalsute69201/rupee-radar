"""Unit tests for Indian currency parsing, formatting, and normalization utilities."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.cleaners.currency import format_inr, normalize_inr_amount, parse_inr


@pytest.mark.parametrize(
    ("input_raw", "expected"),
    [
        ("₹1,23,456.78", Decimal("123456.78")),
        ("1,00,00,000", Decimal("10000000")),
        ("(1,234.56)", Decimal("-1234.56")),
        ("2.5 Lakh", Decimal("250000")),
        ("1.5 Cr", Decimal("15000000")),
        ("₹ 1,000", Decimal("1000")),
        ("10k", Decimal("10000")),
        ("1.25 Lacs", Decimal("125000")),
        ("-2.5 Crore", Decimal("-25000000")),
        ("(₹ 50 Lakhs)", Decimal("-5000000")),
        ("500.00 Dr", Decimal("-500.00")),
        ("1200.00 Cr", Decimal("12000000000")),
        ("+450.00", Decimal("450.00")),
        ("-0", Decimal("0")),
        ("1,23,45,6789", Decimal("123456789")),
        ("100.999", Decimal("101.00")),
        ("₹\u00a01,500.00\u200b", Decimal("1500.00")),
        ("INR 5,000.50", Decimal("5000.50")),
        ("Rs. 250", Decimal("250")),
        ("Rs 10,000", Decimal("10000")),
        ("$100.50", Decimal("100.50")),
        ("€200.00", Decimal("200.00")),
        (".75", Decimal("0.75")),
        ("-.50", Decimal("-0.50")),
    ],
)
def test_parse_inr_valid(input_raw: str, expected: Decimal) -> None:
    """Verify parse_inr correctly parses diverse Indian currency notations."""
    assert parse_inr(input_raw) == expected


@pytest.mark.parametrize(
    "invalid_input",
    [
        "",
        "    ",
        "₹",
        "abc",
        "1.2.3",
        "1E+5",
        "1e5",
        "2.5e-3",
        "()",
        "₹ -",
        "--500",
        "100..50",
        "Lakh",
    ],
)
def test_parse_inr_invalid_raises_value_error(invalid_input: str) -> None:
    """Verify invalid or corrupted currency inputs raise ValueError."""
    with pytest.raises(ValueError):
        parse_inr(invalid_input)


def test_parse_inr_type_error() -> None:
    """Verify non-string inputs raise TypeError."""
    with pytest.raises(TypeError, match="Expected str"):
        parse_inr(12345)  # type: ignore[arg-type]


def test_format_inr_standard_examples() -> None:
    """Verify format_inr against standard specification test cases."""
    # Standard 2 decimal paisa formatting
    assert format_inr(Decimal("1234567.89")) == "12,34,567.89"

    # Whole rupee formatting (paisa=False)
    assert format_inr(Decimal("1234567"), paisa=False) == "12,34,567"

    # Negative value with symbol
    assert format_inr(Decimal("-1234.5"), include_symbol=True) == "-₹1,234.50"

    # Indian crore grouping
    assert format_inr(Decimal("10000000"), paisa=False) == "1,00,00,000"
    assert format_inr(Decimal("10000000"), paisa=True) == "1,00,00,000.00"


def test_format_inr_accounting_mode() -> None:
    """Verify format_inr in accounting mode parenthesizes negative values."""
    assert format_inr(Decimal("-1234.50"), include_symbol=True, accounting=True) == "(₹1,234.50)"
    assert format_inr(Decimal("-1234.50"), include_symbol=False, accounting=True) == "(1,234.50)"
    # Positive values are not wrapped
    assert format_inr(Decimal("1234.50"), include_symbol=True, accounting=True) == "₹1,234.50"


def test_format_inr_boundary_groupings() -> None:
    """Verify Indian grouping thresholds: <=999, thousands, lakhs, crores."""
    assert format_inr(Decimal("0"), paisa=False) == "0"
    assert format_inr(Decimal("9"), paisa=False) == "9"
    assert format_inr(Decimal("99"), paisa=False) == "99"
    assert format_inr(Decimal("999"), paisa=False) == "999"
    assert format_inr(Decimal("1000"), paisa=False) == "1,000"
    assert format_inr(Decimal("10000"), paisa=False) == "10,000"
    assert format_inr(Decimal("100000"), paisa=False) == "1,00,000"
    assert format_inr(Decimal("1000000"), paisa=False) == "10,00,000"
    assert format_inr(Decimal("10000000"), paisa=False) == "1,00,00,000"
    assert format_inr(Decimal("100000000"), paisa=False) == "10,00,00,000"


def test_format_inr_round_half_up() -> None:
    """Verify commercial ROUND_HALF_UP rounding for fractional paisa."""
    assert format_inr(Decimal("10.005")) == "10.01"
    assert format_inr(Decimal("10.004")) == "10.00"
    assert format_inr(Decimal("10.5"), paisa=False) == "11"
    assert format_inr(Decimal("10.4"), paisa=False) == "10"


def test_currency_round_trip() -> None:
    """Verify that formatting and parsing round-trips correctly."""
    original = Decimal("9876543.21")
    formatted = format_inr(original)
    assert formatted == "98,76,543.21"
    assert parse_inr(formatted) == original

    # Round trip with symbol
    formatted_sym = format_inr(original, include_symbol=True)
    assert formatted_sym == "₹98,76,543.21"
    assert parse_inr(formatted_sym) == original

    # Round trip with negative and accounting
    neg_val = Decimal("-54321.50")
    formatted_acc = format_inr(neg_val, include_symbol=True, accounting=True)
    assert formatted_acc == "(₹54,321.50)"
    assert parse_inr(formatted_acc) == neg_val


def test_normalize_inr_amount() -> None:
    """Verify normalize_inr_amount converts diverse numeric types into canonical Decimal."""
    # From str
    assert normalize_inr_amount("₹1,23,456.78") == Decimal("123456.78")

    # From Decimal
    assert normalize_inr_amount(Decimal("123456.78")) == Decimal("123456.78")

    # From int
    assert normalize_inr_amount(500) == Decimal("500")

    # From float: must not suffer from IEEE 754 precision artifacts
    normalized_float = normalize_inr_amount(0.1)
    assert normalized_float == Decimal("0.1")
    # Decimal(0.1) produces Decimal('0.1000000000000000055511151231257827021181583404541015625')
    assert str(normalized_float) == "0.1"

    # Negative zero handling
    assert normalize_inr_amount(Decimal("-0")) == Decimal("0")
    assert normalize_inr_amount(-0) == Decimal("0")
    assert normalize_inr_amount(-0.0) == Decimal("0")

    # Unsupported types
    with pytest.raises(TypeError, match="Unsupported type"):
        normalize_inr_amount(None)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="Unsupported type"):
        normalize_inr_amount([100])  # type: ignore[arg-type]
