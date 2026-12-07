"""Indian currency parsing, formatting, and normalization utilities.

This module provides deterministic, stdlib-only parsing and formatting for the
Indian numbering system (lakh/crore grouping, ₹ symbol, paisa decimals).

Design & Engineering Decisions:
1. Stdlib-only (re, decimal, unicodedata):
   Avoids external dependencies like `babel`, `moneyparse`, or `indgroup`.
   These packages introduce system locale dependencies (e.g., missing `en_IN` locales
   on Windows/minimal containers) and rigid validation rules that break on messy bank data.
2. Lenient Input Parsing:
   Bank CSV exports frequently possess malformed or inconsistent comma placements
   (e.g., mixed US 1,234,567 vs Indian 12,34,567, or trailing extra digits). Commas are
   treated purely as decorative visual noise and stripped before numeric conversion.
3. Strict Output Formatting:
   Output adheres strictly to the Reserve Bank of India / Indian financial standard:
   last 3 digits in the first group, followed by groups of 2 digits to the left.
4. ROUND_HALF_UP Rounding:
   Python's default Decimal context uses ROUND_HALF_EVEN (banker's rounding). Indian
   commercial and retail banking standards mandate ROUND_HALF_UP (0.5 paisa rounds up).
5. Float Sanitization via str():
   Converting float directly via Decimal(0.1) produces IEEE 754 precision artifacts
   (0.1000000000000000055511151231257827...). Passing str(0.1) ensures exact decimal representation.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# Currency symbols tolerated during input parsing
CURRENCY_SYMBOLS_PATTERN: re.Pattern[str] = re.compile(r"[₹$€£¥]")

# Common currency textual prefixes (e.g., INR, Rs., Rs, Rupee)
CURRENCY_PREFIX_PATTERN: re.Pattern[str] = re.compile(r"(?i)^\s*(?:inr|rs\.?|rupees?)\s*")
CURRENCY_SUFFIX_PATTERN: re.Pattern[str] = re.compile(r"(?i)\s*(?:inr|rs\.?|rupees?)\s*$")

# Magnitude multiplier regex (case-insensitive)
MAGNITUDE_PATTERN: re.Pattern[str] = re.compile(
    r"^\s*([-+]?[\d,.]+)\s*(lakhs?|lacs?|crores?|cr|thousands?|k|l)\b\s*$",
    re.IGNORECASE,
)

# Multiplier mapping for Indian financial magnitudes
MAGNITUDE_MULTIPLIERS: dict[str, Decimal] = {
    "l": Decimal("100000"),
    "lakh": Decimal("100000"),
    "lac": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "lacs": Decimal("100000"),
    "cr": Decimal("10000000"),
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
    "k": Decimal("1000"),
    "thousand": Decimal("1000"),
    "thousands": Decimal("1000"),
}

# Scientific notation pattern check
SCIENTIFIC_NOTATION_PATTERN: re.Pattern[str] = re.compile(r"\d+\s*[eE][+-]?\d+")


def parse_inr(raw: str) -> Decimal:
    """Parse an Indian currency string into a canonical signed Decimal.

    Handles:
    - ₹ (U+20B9) and other currency symbol prefixes/suffixes
    - Indian grouping commas (e.g. 1,00,000) and US grouping commas (100,000)
    - Accounting negatives: (1,234.56) -> -1234.56
    - Dr / Cr indicators: 500.00 Dr -> -500.00, 1200.00 Cr -> 1200.00
    - Text magnitude suffixes: '2.5 Lakh' -> 250000, '1.5 Cr' -> 15000000
    - Stray unicode spaces (non-breaking, zero-width)

    Args:
        raw: Raw currency string from statement or user input.

    Returns:
        Canonical Decimal value. Outflows/expenses are negative; inflows are positive.

    Raises:
        ValueError: If input is empty, purely non-numeric, contains multiple decimal
            points, or uses unsupported formats like scientific notation.
        TypeError: If raw is not a string.
    """
    if not isinstance(raw, str):
        raise TypeError(f"Expected str input for parse_inr, got {type(raw).__name__}")

    # 1. Unicode normalization and stray noise removal
    cleaned = unicodedata.normalize("NFKC", raw)
    cleaned = cleaned.replace("\u00a0", " ").replace("\u200b", "").strip()

    if not cleaned:
        raise ValueError(f"Cannot parse amount from empty or whitespace string: {raw!r}")

    # 2. Reject scientific notation (e.g. 1E+5)
    if SCIENTIFIC_NOTATION_PATTERN.search(cleaned):
        raise ValueError(f"Scientific notation is not supported in statement amounts: {raw!r}")

    is_negative = False

    # 3. Handle accounting negatives: parenthesized strings like (1,234.56)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        is_negative = True
        cleaned = cleaned[1:-1].strip()
        if not cleaned:
            raise ValueError(f"Empty accounting parentheses: {raw!r}")

    # 4. Remove currency symbols and word tokens
    cleaned = CURRENCY_SYMBOLS_PATTERN.sub("", cleaned).strip()
    cleaned = CURRENCY_PREFIX_PATTERN.sub("", cleaned).strip()
    cleaned = CURRENCY_SUFFIX_PATTERN.sub("", cleaned).strip()

    if not cleaned:
        raise ValueError(f"Amount string contains only currency symbols or words: {raw!r}")

    # 5. Handle magnitude suffixes (e.g., '2.5 Lakh', '1.5 Cr', '10k')
    mag_match = MAGNITUDE_PATTERN.match(cleaned)
    if mag_match:
        num_str, unit_str = mag_match.groups()
        unit_key = unit_str.lower()
        multiplier = MAGNITUDE_MULTIPLIERS.get(unit_key)
        if multiplier is None:
            raise ValueError(f"Unrecognized magnitude suffix {unit_str!r} in amount: {raw!r}")

        base_val = parse_inr(num_str)
        total = base_val * multiplier
        if is_negative:
            total = -abs(total)
        # Avoid trailing zero exponent for integer amounts
        if total == total.to_integral():
            total = total.to_integral()
        return Decimal("0") if total == Decimal("0") else total

    # 6. Check for leading/trailing signs or Dr/Cr indicators
    if cleaned.startswith("-"):
        is_negative = True
        cleaned = cleaned[1:].strip()
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:].strip()

    if cleaned.lower().endswith("dr"):
        is_negative = True
        cleaned = cleaned[:-2].strip()
    elif cleaned.lower().endswith("cr"):
        cleaned = cleaned[:-2].strip()

    # 7. Check for multiple decimal points
    if cleaned.count(".") > 1:
        raise ValueError(f"Multiple decimal points encountered in amount: {raw!r}")

    # 8. Strip commas and internal whitespace
    cleaned = cleaned.replace(",", "").replace(" ", "")

    # Validate remaining numeric structure
    if not re.match(r"^(?:\d+(?:\.\d+)?|\.\d+)$", cleaned):
        raise ValueError(f"Cannot parse non-numeric amount: {raw!r}")

    # 9. Convert to Decimal
    try:
        val = Decimal(cleaned)
    except InvalidOperation as err:
        raise ValueError(f"Invalid decimal string: {raw!r}") from err

    # 10. Quantize fractional paisa (> 2 decimal places) using ROUND_HALF_UP
    exp = val.as_tuple().exponent
    if isinstance(exp, int) and exp < -2:
        val = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if is_negative:
        val = -abs(val)

    # 11. Normalize negative zero to positive zero
    if val == Decimal("0"):
        return Decimal("0")

    return val


def format_inr(
    value: Decimal,
    include_symbol: bool = False,
    paisa: bool = True,
    accounting: bool = False,
) -> str:
    """Format a Decimal value into standard Indian currency representation.

    Indian Numbering Grouping System:
    - Values <= 999: no grouping (e.g. 999)
    - Values > 999: last 3 digits grouped, followed by groups of 2 digits
      (e.g. 1,00,000 for one lakh, 1,00,00,000 for one crore)

    Args:
        value: Numeric Decimal value to format.
        include_symbol: When True, prefixes the '₹' symbol directly (e.g. ₹1,234.56).
        paisa: When True, formats with 2 decimal places. When False, rounds to whole rupees.
        accounting: When True, formats negative numbers in parentheses: (₹1,234.50).
            When False, formats negative numbers with a leading minus: -₹1,234.50.

    Returns:
        Formatted Indian currency string.
    """
    is_negative = value < Decimal("0")
    abs_val = abs(value)

    # Financial rounding using standard commercial ROUND_HALF_UP
    if paisa:
        quantized = abs_val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        quantized = abs_val.quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    parts = str(quantized).split(".")
    int_str = parts[0]
    frac_str = parts[1] if len(parts) > 1 else ""

    # Apply Indian grouping (last 3, then pairs of 2)
    if len(int_str) <= 3:
        grouped_int = int_str
    else:
        last_three = int_str[-3:]
        remaining = int_str[:-3]
        pairs: list[str] = []
        while len(remaining) > 2:
            pairs.append(remaining[-2:])
            remaining = remaining[:-2]
        if remaining:
            pairs.append(remaining)
        pairs.reverse()
        grouped_int = f"{','.join(pairs)},{last_three}"

    if paisa:
        num_str = f"{grouped_int}.{frac_str}"
    else:
        num_str = grouped_int

    symbol = "₹" if include_symbol else ""

    if is_negative:
        if accounting:
            return f"({symbol}{num_str})"
        return f"-{symbol}{num_str}"

    return f"{symbol}{num_str}"


def normalize_inr_amount(raw: str | Decimal | int | float) -> Decimal:
    """Convenience wrapper that converts any currency/numeric type to canonical Decimal.

    Conversions:
    - str: Parsed via `parse_inr(raw)`.
    - Decimal: Returned directly (canonical representation), with negative zero normalized.
    - int: Converted directly via `Decimal(raw)`.
    - float: Converted safely via `Decimal(str(raw))` to prevent IEEE 754 precision artifacts.

    Args:
        raw: Value in string, Decimal, integer, or floating-point representation.

    Returns:
        Canonical Decimal value.

    Raises:
        TypeError: If raw is of an unsupported type.
        ValueError: If a string cannot be parsed as a valid amount.
    """
    if isinstance(raw, str):
        return parse_inr(raw)
    if isinstance(raw, Decimal):
        return Decimal("0") if raw == Decimal("0") else raw
    if isinstance(raw, int):
        val = Decimal(raw)
        return Decimal("0") if val == Decimal("0") else val
    if isinstance(raw, float):
        # Float conversion must always pass through str() representation
        val = Decimal(str(raw))
        return Decimal("0") if val == Decimal("0") else val

    raise TypeError(
        f"Unsupported type for currency normalization: {type(raw).__name__} (value: {raw!r})"
    )
