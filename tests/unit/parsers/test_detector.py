"""Unit tests for HeaderDetector and ColumnMapper auto-detection components."""

from __future__ import annotations

from src.parsers.detector import ColumnMapper, HeaderDetector


def test_header_detector_standard_header() -> None:
    """Verify HeaderDetector identifies header row when located at index 0."""
    rows = [
        ["Date", "Description", "Amount", "Balance"],
        ["2024-01-15", "Swiggy", "-450.00", "84550.00"],
        ["2024-01-16", "Salary", "85000.00", "169550.00"],
    ]
    detector = HeaderDetector()
    assert detector.detect(rows) == 0


def test_header_detector_with_preamble() -> None:
    """Verify HeaderDetector locates the header row preceded by metadata/account info."""
    rows = [
        ["HDFC Bank Account Statement", ""],
        ["Account Number: 1234567890", "Currency: INR"],
        ["Date", "Description", "Amount", "Balance"],
        ["2024-01-15", "Swiggy", "-450.00", "84550.00"],
    ]
    detector = HeaderDetector()
    assert detector.detect(rows) == 2


def test_header_detector_no_qualifying_header() -> None:
    """Verify HeaderDetector returns -1 when tabular rows contain no textual header."""
    # Pure numeric / date rows without text header
    rows = [
        ["2024-01-15", "-450.00"],
        ["2024-01-16", "85000.00"],
    ]
    detector = HeaderDetector()
    assert detector.detect(rows) == -1

    # Empty rows
    assert detector.detect([]) == -1
    assert detector.detect([["", ""], ["   ", " "]]) == -1


def test_header_detector_skips_single_column_rows() -> None:
    """Verify rows with fewer non-empty cells than min_columns are skipped."""
    rows = [
        ["Statement of Accounts"],
        ["Date", "Description", "Amount"],
        ["2024-01-15", "Swiggy", "-450.00"],
    ]
    detector = HeaderDetector(min_columns=2)
    assert detector.detect(rows) == 1


def test_column_mapper_exact_matching() -> None:
    """Verify ColumnMapper maps exact canonical column names."""
    mapper = ColumnMapper()
    headers = ["Date", "Description", "Amount", "Balance"]
    mapping = mapper.map(headers)

    assert mapping["Date"] == "date"
    assert mapping["Description"] == "description"
    assert mapping["Amount"] == "amount"
    # Balance is not mapped because it's not in CANONICAL_ALIASES
    assert "Balance" not in mapping


def test_column_mapper_fuzzy_matching() -> None:
    """Verify ColumnMapper resolves bank-specific abbreviations and typos."""
    mapper = ColumnMapper(fuzzy_threshold=80.0)
    headers = ["Txn Date", "Narration", "Txn Amount"]
    mapping = mapper.map(headers)

    assert mapping["Txn Date"] == "date"
    assert mapping["Narration"] == "description"
    assert mapping["Txn Amount"] == "amount"


def test_column_mapper_duplicate_collision_prevention() -> None:
    """Verify multiple headers resolving to the same canonical field are not overwritten."""
    mapper = ColumnMapper()
    headers = ["Amount", "Total Amount", "Date", "Description"]
    mapping = mapper.map(headers)

    # First match "Amount" claims "amount", "Total Amount" is ignored/unmapped
    assert mapping["Amount"] == "amount"
    assert "Total Amount" not in mapping


def test_detect_schema_complete() -> None:
    """Verify detect_schema produces a fully usable DetectedSchema."""
    rows = [
        ["Account Statement"],
        ["Date", "Description", "Amount", "Category"],
        ["2024-01-15", "Swiggy", "-450.00", "DINING"],
    ]
    mapper = ColumnMapper()
    schema = mapper.detect_schema(rows)

    assert schema.header_row_index == 1
    assert schema.is_usable is True
    assert schema.confidence == 1.0
    assert len(schema.missing_required_fields) == 0
    assert schema.column_mapping["Date"] == "date"
    assert schema.column_mapping["Description"] == "description"
    assert schema.column_mapping["Amount"] == "amount"
    assert schema.column_mapping["Category"] == "category"


def test_detect_schema_missing_required_fields() -> None:
    """Verify detect_schema detects missing required fields and sets is_usable=False."""
    rows = [
        ["Date", "Description", "Category"],
        ["2024-01-15", "Swiggy", "DINING"],
    ]
    mapper = ColumnMapper()
    schema = mapper.detect_schema(rows)

    assert schema.header_row_index == 0
    assert schema.is_usable is False
    assert "amount" in schema.missing_required_fields
    assert schema.confidence < 1.0


def test_detect_schema_headerless() -> None:
    """Verify detect_schema behavior when no header can be found."""
    rows = [
        ["2024-01-15", "100.00"],
        ["2024-01-16", "200.00"],
    ]
    mapper = ColumnMapper()
    schema = mapper.detect_schema(rows)

    assert schema.header_row_index == -1
    assert schema.is_usable is False
    assert schema.confidence == 0.0
    assert set(schema.missing_required_fields) == {"amount", "date", "description"}
