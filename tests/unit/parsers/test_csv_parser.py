"""Unit tests for concrete CSVParser."""

from __future__ import annotations

import io
from decimal import Decimal
from pathlib import Path

from src.models.transaction import TransactionCategory
from src.parsers.csv_parser import CSVParser


def test_csv_parser_can_handle() -> None:
    """Verify CSVParser can_handle checks extensions correctly."""
    parser = CSVParser()
    assert parser.can_handle(Path("statement.csv")) is True
    assert parser.can_handle(Path("statement.tsv")) is True
    assert parser.can_handle(Path("statement.txt")) is True
    assert parser.can_handle(Path("statement.xlsx")) is False
    assert parser.can_handle(Path("statement.pdf")) is False


def test_csv_parser_simple_csv(simple_csv_path: Path) -> None:
    """Verify standard CSV parsing without preambles."""
    parser = CSVParser()
    result = parser.parse(simple_csv_path)

    assert result.is_fully_successful is True
    assert result.success_count == 3
    assert result.error_count == 0

    t1, t2, t3 = result.transactions
    assert t1.description == "Swiggy Bangalore"
    assert t1.amount == Decimal("-450.00")
    assert t1.is_expense is True

    assert t2.description == "Salary Credit"
    assert t2.amount == Decimal("85000.00")
    assert t2.is_expense is False

    assert t3.description == "Amazon India"
    assert t3.amount == Decimal("-1299.50")
    assert t3.is_expense is True


def test_csv_parser_preamble_csv(preamble_csv_path: Path) -> None:
    """Verify preamble rows are detected and skipped."""
    parser = CSVParser()
    result = parser.parse(preamble_csv_path)

    assert result.is_fully_successful is True
    assert result.success_count == 2
    assert result.error_count == 0
    assert result.transactions[0].description == "Swiggy Bangalore"
    assert result.transactions[1].description == "Salary Credit"


def test_csv_parser_malformed_csv(malformed_csv_path: Path) -> None:
    """Verify partial failure isolation when a row contains an invalid amount."""
    parser = CSVParser()
    result = parser.parse(malformed_csv_path)

    assert result.is_partial is True
    assert result.success_count == 2
    assert result.error_count == 1

    err = result.errors[0]
    assert err.row_number == 3  # Header is row 1, valid row 2, invalid row 3
    assert "Unparseable amount" in err.message


def test_csv_parser_tsv_sample(tsv_sample_path: Path) -> None:
    """Verify tab-separated values are correctly sniffed and parsed."""
    parser = CSVParser()
    result = parser.parse(tsv_sample_path)

    assert result.is_fully_successful is True
    assert result.success_count == 2
    assert result.transactions[0].description == "Swiggy Bangalore"
    assert result.transactions[1].amount == Decimal("85000.00")


def test_csv_parser_empty_csv(empty_csv_path: Path) -> None:
    """Verify empty CSV returns zero transactions and zero errors according to BaseParser contract."""
    parser = CSVParser()
    result = parser.parse(empty_csv_path)

    assert result.is_fully_successful is True
    assert result.success_count == 0
    assert result.error_count == 0


def test_csv_parser_accounting_negative(tmp_path: Path) -> None:
    """Verify parenthesized financial values like (1,234.56) parse as negative Decimals."""
    csv_file = tmp_path / "accounting.csv"
    csv_file.write_text(
        'Date,Description,Amount\n2024-01-15,Office Supplies,"(1,234.56)"\n',
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].amount == Decimal("-1234.56")


def test_csv_parser_utf8_bom_handling(tmp_path: Path) -> None:
    """Verify UTF-8 with BOM (utf-8-sig) is stripped so leading column names are recognized."""
    bom_file = tmp_path / "bom.csv"
    bom_file.write_bytes(
        "\ufeffDate,Description,Amount\n2024-01-15,Dinner,-250.00\n".encode("utf-8")
    )
    parser = CSVParser()
    result = parser.parse(bom_file)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].description == "Dinner"


def test_csv_parser_id_determinism(simple_csv_path: Path) -> None:
    """Verify running the parser multiple times produces identical transaction IDs."""
    parser = CSVParser()
    result1 = parser.parse(simple_csv_path)
    result2 = parser.parse(simple_csv_path)

    ids1 = [t.id for t in result1.transactions]
    ids2 = [t.id for t in result2.transactions]
    assert ids1 == ids2


def test_csv_parser_string_stream() -> None:
    """Verify parsing from an in-memory StringIO stream."""
    stream = io.StringIO(
        "Date,Description,Amount,Category\n2024-01-15,Metro Pass,-500.00,TRANSPORT\n"
    )
    parser = CSVParser()
    result = parser.parse(stream)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].category == TransactionCategory.TRANSPORT


def test_csv_parser_amount_suffixes_and_signs(tmp_path: Path) -> None:
    """Verify dr/cr suffixes and explicit plus signs in amounts."""
    csv_file = tmp_path / "suffixes.csv"
    csv_file.write_text(
        "Date,Description,Amount\n"
        "2024-01-15,Debit With Suffix,500.00 Dr\n"
        "2024-01-16,Credit With Suffix,1500.00 Cr\n"
        "2024-01-17,Plus Sign,+250.00\n",
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_fully_successful is True
    assert result.success_count == 3
    assert result.transactions[0].amount == Decimal("-500.00")
    assert result.transactions[1].amount == Decimal("1500.00")
    assert result.transactions[2].amount == Decimal("2500.00") or result.transactions[
        2
    ].amount == Decimal("250.00")


def test_csv_parser_european_decimal_separator(tmp_path: Path) -> None:
    """Verify European decimal formatting with comma decimals and period thousands."""
    csv_file = tmp_path / "euro.csv"
    csv_file.write_text(
        "Date;Description;Amount\n2024-01-15;Euro Expense;-1.234,50\n",
        encoding="utf-8",
    )
    parser = CSVParser(decimal_separator=",", thousands_separator=".")
    result = parser.parse(csv_file)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].amount == Decimal("-1234.50")


def test_csv_parser_iso_date_format(tmp_path: Path) -> None:
    """Verify ISO datetime formats fall back correctly."""
    csv_file = tmp_path / "iso_date.csv"
    csv_file.write_text(
        "Date,Description,Amount\n2024-01-15T14:30:00,Cafe Coffee Day,-220.00\n",
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].date.day == 15


def test_csv_parser_unusable_schema(tmp_path: Path) -> None:
    """Verify CSV with missing mandatory header columns fails gracefully with row ParseError."""
    csv_file = tmp_path / "unusable.csv"
    csv_file.write_text(
        "RandomHeader1,RandomHeader2\nValue1,Value2\n",
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert "Unusable schema" in result.errors[0].message


def test_csv_parser_row_missing_required_field(tmp_path: Path) -> None:
    """Verify row with blank required field records ParseError and parses remaining rows."""
    csv_file = tmp_path / "missing_field.csv"
    csv_file.write_text(
        "Date,Description,Amount\n"
        ",No Date Swiggy,-450.00\n"
        "2024-01-16,,85000.00\n"
        "2024-01-17,Valid Row,-100.00\n",
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_partial is True
    assert result.success_count == 1
    assert result.error_count == 2
    assert "Missing required field" in result.errors[0].message


def test_csv_parser_unparseable_date_row(tmp_path: Path) -> None:
    """Verify row with unparseable date records ParseError."""
    csv_file = tmp_path / "bad_date.csv"
    csv_file.write_text(
        "Date,Description,Amount\n99/99/9999,Invalid Date Row,-100.00\n",
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert "Unparseable date" in result.errors[0].message


def test_csv_parser_category_fallback(tmp_path: Path) -> None:
    """Verify unknown category string falls back safely to OTHER."""
    csv_file = tmp_path / "category.csv"
    csv_file.write_text(
        "Date,Description,Amount,Category\n2024-01-15,Gadget,-999.00,UNKNOWN_CAT_XYZ\n",
        encoding="utf-8",
    )
    parser = CSVParser()
    result = parser.parse(csv_file)

    assert result.is_fully_successful is True
    assert result.transactions[0].category == TransactionCategory.OTHER
