"""Column-level date disambiguation and parsing layer.

This module resolves ambiguous date formats (e.g. 05/09/2024 -> DD/MM vs MM/DD)
using column-wide consensus and range-based heuristics rather than naive per-row guessing.

Design & Architectural Principles:
1. Column-Level Consensus:
   A single value like '01/02/2024' is mathematically ambiguous (Jan 2 or Feb 1).
   If any row in the statement column contains a segment > 12 (e.g. '13/02/2024'),
   the entire column is definitively identified as DD/MM. Per-row guessing can produce
   catastrophic intra-statement inconsistencies.
2. Explicit Ambiguity Reporting:
   When no disambiguating row exists across the entire column, the engine falls back
   to a configurable default (day_first=True for Indian financial statements) and explicitly
   records ambiguity_resolved_by="default" rather than hiding the uncertainty.
3. Fail-Fast on Mixed Formats:
   When a column contains conflicting confirmed formats (e.g., both 13/01/2024 and 01/13/2024),
   the column is flagged as 'mixed' with UNKNOWN format rather than silently coercing or corrupting data.
4. Stdlib-Only (datetime, re, collections):
   Avoids dependencies on `python-dateutil` or `dateparser` which make uncontrolled global assumptions
   and lack column-consensus auditing diagnostics.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

# Recognized non-date placeholders in financial statement exports
NON_DATE_PLACEHOLDERS: frozenset[str] = frozenset(
    {"n/a", "na", "-", "--", "—", "tbd", "null", "none", "nil"}
)

# Ordered strptime patterns per format layout
DD_MM_PATTERNS: list[str] = [
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d.%m.%y",
]

MM_DD_PATTERNS: list[str] = [
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%m.%d.%Y",
    "%m/%d/%y",
    "%m-%d-%y",
    "%m.%d.%y",
]

ISO_PATTERNS: list[str] = [
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
]

MONTH_NAME_PATTERNS: list[str] = [
    "%d-%b-%Y",
    "%d %b %Y",
    "%d-%B-%Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%b-%d-%Y",
    "%b %d %Y",
    "%d/%b/%Y",
    "%d/%B/%Y",
    "%d-%b-%y",
    "%d %b %y",
    "%d-%B-%y",
    "%d %B %y",
    "%Y-%b-%d",
    "%Y-%B-%d",
]


class DateFormat(Enum):
    """Supported date layout categories for column-level inference.

    Note on UNKNOWN:
    The UNKNOWN enum member represents an unidentifiable, conflicting, or empty date layout.
    In Python Enum, UNKNOWN holds None as its underlying value to indicate absence of format.
    """

    ISO = "%Y-%m-%d"
    DD_MM_YYYY = "%d/%m/%Y"
    MM_DD_YYYY = "%m/%d/%Y"
    MONTH_NAME = "MONTH_NAME"
    UNKNOWN = None


class DateColumnResult(BaseModel):
    """Outcome of column-level date parsing, format inference, and disambiguation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dates: list[date | None] = Field(
        description="Parsed date objects in original input order; None for unparseable or empty values"
    )
    detected_format: DateFormat = Field(
        description="Canonical date format layout inferred for the column"
    )
    ambiguity_resolved_by: str = Field(
        description="Resolution strategy applied: 'range', 'default', 'unambiguous', or 'mixed'"
    )
    ambiguous_count: int = Field(
        ge=0,
        description="Number of values whose day and month were both <= 12 prior to disambiguation",
    )
    error_count: int = Field(
        ge=0,
        description="Count of values that failed to parse into valid dates (excluding blank rows)",
    )

    @property
    def is_fully_resolved(self) -> bool:
        """Return True if parsing completed with zero errors and no mixed format conflicts."""
        return self.error_count == 0 and self.ambiguity_resolved_by != "mixed"


def _normalize_date_string(raw: str) -> str:
    """Normalize raw date strings by stripping noise, non-breaking spaces, and timestamps.

    Args:
        raw: Raw date cell string.

    Returns:
        Cleaned date string with time component stripped and ISO slashes normalized to hyphens.
    """
    cleaned = raw.replace("\u00a0", " ").replace("\u200b", "").strip()
    if not cleaned:
        return ""

    # Strip time component if present (e.g. '2024-01-15 10:30:00', '15/01/2024T10:30:00')
    cleaned = re.sub(
        r"[T\s]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:\s*[APap][Mm])?.*$",
        "",
        cleaned,
    ).strip()

    # Convert YYYY/MM/DD or YYYY.MM.DD into YYYY-MM-DD for ISO detection
    iso_slash = re.match(r"^(\d{4})[/.](\d{1,2})[/.](\d{1,2})$", cleaned)
    if iso_slash:
        y, m, d = iso_slash.groups()
        return f"{y}-{int(m):02d}-{int(d):02d}"

    return cleaned


def _classify_ambiguous(value: str) -> tuple[str, int, int] | None:
    """Classify a numeric separated date string into day/month segments.

    Inspects values matching ^D{1,2}[/-.]D{1,2}[/-.]D{2,4}$ to determine if either
    segment exceeds 12, thereby disambiguating DD/MM vs MM/DD.

    Args:
        value: Cleaned date string.

    Returns:
        tuple of (status, segment_a, segment_b):
        - ('dd', a, b) if a > 12 and b <= 12 (DD/MM confirmed)
        - ('mm', b, a) if b > 12 and a <= 12 (MM/DD confirmed)
        - ('ambiguous', a, b) if 1 <= a <= 12 and 1 <= b <= 12
        - ('invalid', a, b) if both > 12, or either is 0
        - None if value is not a numeric separated date
    """
    m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$", value)
    if not m:
        return None

    a, b = int(m.group(1)), int(m.group(2))
    if a == 0 or b == 0 or (a > 12 and b > 12):
        return ("invalid", a, b)
    if a > 12 and b <= 12:
        return ("dd", a, b)
    if b > 12 and a <= 12:
        return ("mm", b, a)

    return ("ambiguous", a, b)


def _parse_with_format(value: str, fmt: DateFormat) -> date | None:
    """Attempt parsing a single normalized string under the specified DateFormat layout.

    Args:
        value: Cleaned date string.
        fmt: Inferred or targeted DateFormat.

    Returns:
        datetime.date on success, or None if the value fails to parse.
    """
    patterns: list[str]
    if fmt == DateFormat.DD_MM_YYYY:
        patterns = DD_MM_PATTERNS
    elif fmt == DateFormat.MM_DD_YYYY:
        patterns = MM_DD_PATTERNS
    elif fmt == DateFormat.ISO:
        patterns = ISO_PATTERNS
    elif fmt == DateFormat.MONTH_NAME:
        patterns = MONTH_NAME_PATTERNS
    else:
        # UNKNOWN or mixed: attempt across all supported patterns
        patterns = DD_MM_PATTERNS + MM_DD_PATTERNS + ISO_PATTERNS + MONTH_NAME_PATTERNS

    for pat in patterns:
        try:
            return datetime.strptime(value, pat).date()
        except (ValueError, TypeError):
            continue

    return None


def parse_date_column(
    values: list[str],
    *,
    default_day_first: bool = True,
    date_formats: list[str] | None = None,
) -> DateColumnResult:
    """Disambiguate and parse a column of date strings into canonical datetime.date objects.

    Implements a 5-step column-level resolution pipeline:
    1. Normalize raw values (strip noise, non-breaking spaces, and timestamps).
    2. Fast-path unambiguous formats: If all values parse cleanly under ISO (YYYY-MM-DD)
       or textual month name patterns (e.g. 15-Jan-2024), resolve immediately without guessing.
    3. Range-based classification: Scan all non-empty rows for day segments > 12 to infer
       DD/MM vs MM/DD format across the entire column.
    4. Format resolution & conflict detection: Detect mixed formats (both DD/MM and MM/DD confirmed)
       and surface ambiguity_resolved_by='mixed'. Fall back to default_day_first only when
       all values in the column are ambiguous.
    5. Parse all rows under the resolved layout, recording diagnostics.

    Args:
        values: Sequence of raw date strings from the source statement column.
        default_day_first: When True (default for Indian bank data), ambiguous columns
            fall back to DD_MM_YYYY. When False, falls back to MM_DD_YYYY.
        date_formats: Optional custom strptime patterns to augment standard fallbacks.

    Returns:
        DateColumnResult containing parsed dates, detected format, and ambiguity diagnostics.
    """
    if not values:
        return DateColumnResult(
            dates=[],
            detected_format=DateFormat.UNKNOWN,
            ambiguity_resolved_by="unambiguous",
            ambiguous_count=0,
            error_count=0,
        )

    # Step 1: Normalize all date strings
    normalized = [_normalize_date_string(v) for v in values]

    # Partition non-empty candidates and placeholders
    candidates: list[str] = []
    for norm in normalized:
        if not norm or norm.lower() in NON_DATE_PLACEHOLDERS:
            continue
        candidates.append(norm)

    if not candidates:
        # All rows were blank or placeholders
        error_count = sum(1 for v in normalized if v and v.lower() in NON_DATE_PLACEHOLDERS)
        return DateColumnResult(
            dates=[None] * len(values),
            detected_format=DateFormat.UNKNOWN,
            ambiguity_resolved_by="unambiguous",
            ambiguous_count=0,
            error_count=error_count,
        )

    # Step 2: Fast-path unambiguous formats (ISO and MONTH_NAME)
    # Check if all candidate values parse cleanly as ISO
    all_iso = True
    for c in candidates:
        d = _parse_with_format(c, DateFormat.ISO)
        if d is None:
            all_iso = False
            break

    if all_iso:
        dates: list[date | None] = []
        error_count = 0
        for norm in normalized:
            if not norm:
                dates.append(None)
            elif norm.lower() in NON_DATE_PLACEHOLDERS:
                dates.append(None)
                error_count += 1
            else:
                d = _parse_with_format(norm, DateFormat.ISO)
                if d is not None:
                    dates.append(d)
                else:
                    dates.append(None)
                    error_count += 1
        return DateColumnResult(
            dates=dates,
            detected_format=DateFormat.ISO,
            ambiguity_resolved_by="unambiguous",
            ambiguous_count=0,
            error_count=error_count,
        )

    # Check if all candidate values parse cleanly under MONTH_NAME formats
    all_month_name = True
    for c in candidates:
        d = _parse_with_format(c, DateFormat.MONTH_NAME)
        if d is None:
            all_month_name = False
            break

    if all_month_name:
        dates = []
        error_count = 0
        for norm in normalized:
            if not norm:
                dates.append(None)
            elif norm.lower() in NON_DATE_PLACEHOLDERS:
                dates.append(None)
                error_count += 1
            else:
                d = _parse_with_format(norm, DateFormat.MONTH_NAME)
                if d is not None:
                    dates.append(d)
                else:
                    dates.append(None)
                    error_count += 1
        return DateColumnResult(
            dates=dates,
            detected_format=DateFormat.MONTH_NAME,
            ambiguity_resolved_by="unambiguous",
            ambiguous_count=0,
            error_count=error_count,
        )

    # Step 3: Check for conflicting mixed format families (e.g., ISO mixed with DD/MM)
    has_iso_style = any(re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", c) for c in candidates)
    has_month_name_style = any(re.search(r"[A-Za-z]{3,}", c) for c in candidates)
    has_numeric_separated = any(_classify_ambiguous(c) is not None for c in candidates)

    if (has_iso_style and has_numeric_separated) or (
        has_month_name_style and has_numeric_separated
    ):
        dates = []
        error_count = 0
        for norm in normalized:
            if not norm:
                dates.append(None)
            elif norm.lower() in NON_DATE_PLACEHOLDERS:
                dates.append(None)
                error_count += 1
            else:
                d = _parse_with_format(norm, DateFormat.UNKNOWN)
                if d is not None:
                    dates.append(d)
                else:
                    dates.append(None)
                    error_count += 1
        return DateColumnResult(
            dates=dates,
            detected_format=DateFormat.UNKNOWN,
            ambiguity_resolved_by="mixed",
            ambiguous_count=0,
            error_count=error_count,
        )

    # Step 4: Classify ambiguous values and infer column format
    dd_confirmed = 0
    mm_confirmed = 0
    ambiguous_count = 0

    for c in candidates:
        classification = _classify_ambiguous(c)
        if classification is not None:
            tag, _, _ = classification
            if tag == "dd":
                dd_confirmed += 1
            elif tag == "mm":
                mm_confirmed += 1
            elif tag == "ambiguous":
                ambiguous_count += 1

    detected_format: DateFormat
    ambiguity_resolved_by: str

    if dd_confirmed > 0 and mm_confirmed > 0:
        detected_format = DateFormat.UNKNOWN
        ambiguity_resolved_by = "mixed"
    elif dd_confirmed > 0:
        detected_format = DateFormat.DD_MM_YYYY
        ambiguity_resolved_by = "range"
    elif mm_confirmed > 0:
        detected_format = DateFormat.MM_DD_YYYY
        ambiguity_resolved_by = "range"
    else:
        # All values ambiguous or unclassified
        ambiguity_resolved_by = "default"
        detected_format = DateFormat.DD_MM_YYYY if default_day_first else DateFormat.MM_DD_YYYY

    # Step 5: Parse all values under the resolved format
    dates = []
    error_count = 0

    for norm in normalized:
        if not norm:
            dates.append(None)
            continue

        if norm.lower() in NON_DATE_PLACEHOLDERS:
            dates.append(None)
            error_count += 1
            continue

        d = _parse_with_format(norm, detected_format)
        if d is not None:
            dates.append(d)
        else:
            dates.append(None)
            error_count += 1

    return DateColumnResult(
        dates=dates,
        detected_format=detected_format,
        ambiguity_resolved_by=ambiguity_resolved_by,
        ambiguous_count=ambiguous_count,
        error_count=error_count,
    )
