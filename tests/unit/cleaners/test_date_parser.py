"""Unit tests for column-level date disambiguation and parsing."""

from __future__ import annotations

from datetime import date

from src.cleaners.date_parser import (
    DateColumnResult,
    DateFormat,
    _classify_ambiguous,
    _normalize_date_string,
    _parse_with_format,
    parse_date_column,
)


def test_column_resolves_to_dd_mm_via_range() -> None:
    """Verify range disambiguation when day > 12 confirms DD/MM format."""
    values = ["05/09/2024", "13/09/2024"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.DD_MM_YYYY
    assert result.ambiguity_resolved_by == "range"
    assert result.ambiguous_count == 1
    assert result.error_count == 0
    assert result.is_fully_resolved is True
    assert result.dates == [date(2024, 9, 5), date(2024, 9, 13)]


def test_column_resolves_to_mm_dd_via_range() -> None:
    """Verify range disambiguation when second segment > 12 confirms MM/DD format."""
    values = ["05/09/2024", "09/13/2024"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.MM_DD_YYYY
    assert result.ambiguity_resolved_by == "range"
    assert result.ambiguous_count == 1
    assert result.error_count == 0
    assert result.is_fully_resolved is True
    assert result.dates == [date(2024, 5, 9), date(2024, 9, 13)]


def test_all_ambiguous_column_default_day_first_true() -> None:
    """Verify all-ambiguous column falls back to DD_MM_YYYY when default_day_first=True."""
    values = ["05/09/2024", "01/02/2024"]
    result = parse_date_column(values, default_day_first=True)

    assert result.detected_format == DateFormat.DD_MM_YYYY
    assert result.ambiguity_resolved_by == "default"
    assert result.ambiguous_count == 2
    assert result.error_count == 0
    assert result.is_fully_resolved is True
    assert result.dates == [date(2024, 9, 5), date(2024, 2, 1)]


def test_all_ambiguous_column_default_day_first_false() -> None:
    """Verify all-ambiguous column falls back to MM_DD_YYYY when default_day_first=False."""
    values = ["05/09/2024", "01/02/2024"]
    result = parse_date_column(values, default_day_first=False)

    assert result.detected_format == DateFormat.MM_DD_YYYY
    assert result.ambiguity_resolved_by == "default"
    assert result.ambiguous_count == 2
    assert result.error_count == 0
    assert result.is_fully_resolved is True
    assert result.dates == [date(2024, 5, 9), date(2024, 1, 2)]


def test_iso_fast_path() -> None:
    """Verify ISO formatted dates bypass ambiguous classification."""
    values = ["2024-01-15", "2024-02-20"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.ISO
    assert result.ambiguity_resolved_by == "unambiguous"
    assert result.ambiguous_count == 0
    assert result.error_count == 0
    assert result.is_fully_resolved is True
    assert result.dates == [date(2024, 1, 15), date(2024, 2, 20)]


def test_iso_with_slashes_and_timestamps() -> None:
    """Verify ISO format with slashes and time components parses cleanly."""
    values = ["2024/01/15 10:30:00", "2024/01/16T14:45:00"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.ISO
    assert result.ambiguity_resolved_by == "unambiguous"
    assert result.dates == [date(2024, 1, 15), date(2024, 1, 16)]


def test_month_name_fast_path() -> None:
    """Verify month-name textual dates parse without ambiguity."""
    values = ["15-Jan-2024", "16 January 2024", "Feb 20, 2024"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.MONTH_NAME
    assert result.ambiguity_resolved_by == "unambiguous"
    assert result.ambiguous_count == 0
    assert result.error_count == 0
    assert result.is_fully_resolved is True
    assert result.dates == [date(2024, 1, 15), date(2024, 1, 16), date(2024, 2, 20)]


def test_mixed_conflicting_formats() -> None:
    """Verify column containing contradictory confirmed formats is flagged as mixed."""
    values = ["13/09/2024", "09/13/2024"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.UNKNOWN
    assert result.ambiguity_resolved_by == "mixed"
    assert result.is_fully_resolved is False
    assert result.dates == [date(2024, 9, 13), date(2024, 9, 13)]


def test_mixed_iso_and_separated_formats() -> None:
    """Verify column mixing ISO and DD/MM formats is flagged as mixed."""
    values = ["2024-01-15", "15/01/2024"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.UNKNOWN
    assert result.ambiguity_resolved_by == "mixed"
    assert result.is_fully_resolved is False


def test_invalid_date_value() -> None:
    """Verify calendar impossible dates return None and increment error_count."""
    values = ["31/02/2024"]
    result = parse_date_column(values)

    assert result.dates == [None]
    assert result.error_count == 1
    assert result.is_fully_resolved is False


def test_empty_column() -> None:
    """Verify empty list input produces empty results without error."""
    result = parse_date_column([])

    assert result.dates == []
    assert result.detected_format == DateFormat.UNKNOWN
    assert result.ambiguity_resolved_by == "unambiguous"
    assert result.ambiguous_count == 0
    assert result.error_count == 0
    assert result.is_fully_resolved is True


def test_blanks_and_placeholders_handling() -> None:
    """Verify blank cells are ignored, while placeholders count towards error_count."""
    values = ["", "   ", "N/A", "-", "15/01/2024"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.DD_MM_YYYY
    # 2 blanks -> None (no error), 2 placeholders -> None (2 errors), 1 valid date
    assert result.dates == [None, None, None, None, date(2024, 1, 15)]
    assert result.error_count == 2
    assert result.is_fully_resolved is False


def test_all_blanks_or_placeholders() -> None:
    """Verify column containing only blanks and placeholders."""
    values = ["", "N/A", "TBD"]
    result = parse_date_column(values)

    assert result.dates == [None, None, None]
    assert result.detected_format == DateFormat.UNKNOWN
    assert result.error_count == 2


def test_two_digit_years() -> None:
    """Verify two-digit year support across DD/MM and MM/DD."""
    values = ["05/09/24", "15/09/24"]
    result = parse_date_column(values)

    assert result.detected_format == DateFormat.DD_MM_YYYY
    assert result.dates == [date(2024, 9, 5), date(2024, 9, 15)]


def test_single_row_ambiguity() -> None:
    """Verify single-row ambiguous column defaults according to default_day_first."""
    res_in = parse_date_column(["05/09/2024"], default_day_first=True)
    assert res_in.detected_format == DateFormat.DD_MM_YYYY
    assert res_in.ambiguity_resolved_by == "default"
    assert res_in.dates == [date(2024, 9, 5)]

    res_us = parse_date_column(["05/09/2024"], default_day_first=False)
    assert res_us.detected_format == DateFormat.MM_DD_YYYY
    assert res_us.ambiguity_resolved_by == "default"
    assert res_us.dates == [date(2024, 5, 9)]


def test_is_fully_resolved_property() -> None:
    """Verify is_fully_resolved behaves according to error_count and ambiguity_resolved_by."""
    r_ok = DateColumnResult(
        dates=[date(2024, 1, 1)],
        detected_format=DateFormat.ISO,
        ambiguity_resolved_by="unambiguous",
        ambiguous_count=0,
        error_count=0,
    )
    assert r_ok.is_fully_resolved is True

    r_err = DateColumnResult(
        dates=[None],
        detected_format=DateFormat.ISO,
        ambiguity_resolved_by="unambiguous",
        ambiguous_count=0,
        error_count=1,
    )
    assert r_err.is_fully_resolved is False

    r_mixed = DateColumnResult(
        dates=[date(2024, 1, 1)],
        detected_format=DateFormat.UNKNOWN,
        ambiguity_resolved_by="mixed",
        ambiguous_count=0,
        error_count=0,
    )
    assert r_mixed.is_fully_resolved is False


def test_private_normalize_date_string() -> None:
    """Verify _normalize_date_string cleans whitespace, timestamps, and ISO slashes."""
    assert _normalize_date_string("  2024-01-15T10:30:00  ") == "2024-01-15"
    assert _normalize_date_string("2024/05/09 14:00") == "2024-05-09"
    assert _normalize_date_string("  \u00a015/01/2024\u200b  ") == "15/01/2024"
    assert _normalize_date_string("") == ""


def test_private_classify_ambiguous() -> None:
    """Verify _classify_ambiguous accurately identifies day/month bounds."""
    assert _classify_ambiguous("13/02/2024") == ("dd", 13, 2)
    assert _classify_ambiguous("02/13/2024") == ("mm", 13, 2)
    assert _classify_ambiguous("05/09/2024") == ("ambiguous", 5, 9)
    assert _classify_ambiguous("13/14/2024") == ("invalid", 13, 14)
    assert _classify_ambiguous("00/05/2024") == ("invalid", 0, 5)
    assert _classify_ambiguous("2024-01-15") is None


def test_private_parse_with_format() -> None:
    """Verify _parse_with_format handles all DateFormat enum variants."""
    assert _parse_with_format("15/01/2024", DateFormat.DD_MM_YYYY) == date(2024, 1, 15)
    assert _parse_with_format("01/15/2024", DateFormat.MM_DD_YYYY) == date(2024, 1, 15)
    assert _parse_with_format("2024-01-15", DateFormat.ISO) == date(2024, 1, 15)
    assert _parse_with_format("15-Jan-2024", DateFormat.MONTH_NAME) == date(2024, 1, 15)
    assert _parse_with_format("invalid", DateFormat.ISO) is None
