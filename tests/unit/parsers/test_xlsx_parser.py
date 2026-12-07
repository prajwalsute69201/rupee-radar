"""Unit tests for concrete XLSXParser."""

from __future__ import annotations

import datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

from src.parsers.xlsx_parser import XLSXParser


def test_xlsx_parser_can_handle() -> None:
    """Verify XLSXParser can_handle checks extensions correctly."""
    parser = XLSXParser()
    assert parser.can_handle(Path("statement.xlsx")) is True
    assert parser.can_handle(Path("statement.xlsm")) is True
    assert parser.can_handle(Path("statement.xls")) is False
    assert parser.can_handle(Path("statement.csv")) is False
    assert parser.can_handle(Path("statement.pdf")) is False


def test_xlsx_parser_standard(sample_xlsx_path: Path) -> None:
    """Verify standard Excel worksheet parsing."""
    parser = XLSXParser()
    result = parser.parse(sample_xlsx_path)

    assert result.is_fully_successful is True
    assert result.success_count == 3
    assert result.error_count == 0

    t1, t2, t3 = result.transactions
    assert t1.description == "Swiggy Bangalore"
    assert t1.amount == Decimal("-450.00")
    assert t2.description == "Salary Credit"
    assert t2.amount == Decimal("85000.00")
    assert t3.description == "Amazon India"
    assert t3.amount == Decimal("-1299.50")


def test_xlsx_parser_list_sheets(sample_xlsx_path: Path) -> None:
    """Verify list_sheets utility inspects sheet names without full load."""
    sheets = XLSXParser.list_sheets(sample_xlsx_path)
    assert sheets == ["Transactions"]


def test_xlsx_parser_with_preamble(tmp_path: Path) -> None:
    """Verify Excel parser skips preamble metadata rows."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Bank Statement", ""])
    ws.append(["Account: 987654321", ""])
    ws.append(["Date", "Description", "Amount"])
    ws.append([datetime.date(2024, 1, 15), "Coffee", -150.00])
    file_path = tmp_path / "preamble.xlsx"
    wb.save(file_path)
    wb.close()

    parser = XLSXParser()
    result = parser.parse(file_path)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].description == "Coffee"


def test_xlsx_parser_specific_sheet_selection(tmp_path: Path) -> None:
    """Verify targeting a specific sheet by name."""
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Summary"
    ws1.append(["Unrelated", "Content"])

    ws2 = wb.create_sheet(title="Statement")
    ws2.append(["Date", "Description", "Amount"])
    ws2.append([datetime.date(2024, 1, 20), "Gym", -2000.00])

    file_path = tmp_path / "multisheet.xlsx"
    wb.save(file_path)
    wb.close()

    parser = XLSXParser(sheet_name="Statement")
    result = parser.parse(file_path)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].description == "Gym"


def test_xlsx_parser_nonexistent_sheet(sample_xlsx_path: Path) -> None:
    """Verify requesting a non-existent sheet records a ParseError."""
    parser = XLSXParser(sheet_name="NonExistentSheet")
    result = parser.parse(sample_xlsx_path)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert result.errors[0].row_number in (0, 1)
    assert "not found" in result.errors[0].message


def test_xlsx_parser_empty_sheet(tmp_path: Path) -> None:
    """Verify empty worksheet produces zero transactions and zero errors per BaseParser contract."""
    wb = openpyxl.Workbook()
    file_path = tmp_path / "empty.xlsx"
    wb.save(file_path)
    wb.close()

    parser = XLSXParser()
    result = parser.parse(file_path)

    assert result.is_fully_successful is True
    assert result.success_count == 0
    assert result.error_count == 0


def test_xlsx_parser_reject_legacy_xls(tmp_path: Path) -> None:
    """Verify passing a legacy .xls path returns an explicit ParseError."""
    xls_path = tmp_path / "legacy.xls"
    xls_path.write_bytes(b"legacy xls mock binary data")

    parser = XLSXParser()
    result = parser.parse(xls_path)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert result.errors[0].row_number in (0, 1)
    assert (
        "old .xls file format" in result.errors[0].message or "Legacy" in result.errors[0].message
    )


def test_xlsx_parser_corrupted_file(tmp_path: Path) -> None:
    """Verify corrupted zip/file returns a ParseError without crashing."""
    corrupt_path = tmp_path / "corrupt.xlsx"
    corrupt_path.write_bytes(b"not an excel zip file")

    parser = XLSXParser()
    result = parser.parse(corrupt_path)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert result.errors[0].row_number in (0, 1)
    assert "Cannot open workbook" in result.errors[0].message


def test_xlsx_parser_sheet_index(sample_xlsx_path: Path) -> None:
    """Verify sheet selection by 0-based integer index."""
    parser = XLSXParser(sheet_name=0)
    result = parser.parse(sample_xlsx_path)

    assert result.is_fully_successful is True
    assert result.success_count == 3


def test_xlsx_parser_sheet_index_out_of_range(sample_xlsx_path: Path) -> None:
    """Verify sheet index out of bounds returns a ParseError."""
    parser = XLSXParser(sheet_name=99)
    result = parser.parse(sample_xlsx_path)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert "out of range" in result.errors[0].message


def test_xlsx_parser_unusable_schema(tmp_path: Path) -> None:
    """Verify workbook missing mandatory columns fails schema check."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Col1", "Col2"])
    ws.append(["Val1", "Val2"])
    file_path = tmp_path / "unusable.xlsx"
    wb.save(file_path)
    wb.close()

    parser = XLSXParser()
    result = parser.parse(file_path)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert "Unusable schema" in result.errors[0].message


def test_xlsx_parser_row_errors(tmp_path: Path) -> None:
    """Verify row parsing errors (invalid date, unparseable amount, empty description)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Date", "Description", "Amount", "Category"])
    ws.append(["invalid-date", "Test 1", -100.0, "DINING"])
    ws.append([datetime.date(2024, 1, 15), "Test 2", "not-a-number", "DINING"])
    ws.append([datetime.date(2024, 1, 16), "   ", -200.0, "DINING"])
    ws.append([datetime.date(2024, 1, 17), "Valid Entry", -300.0, "UNKNOWN_CAT"])
    file_path = tmp_path / "errors.xlsx"
    wb.save(file_path)
    wb.close()

    parser = XLSXParser()
    result = parser.parse(file_path)

    assert result.is_partial is True
    assert result.success_count == 1
    assert result.error_count == 3


def test_xlsx_parser_bytes_io_stream(sample_xlsx_path: Path) -> None:
    """Verify parsing from an in-memory BytesIO stream."""
    import io

    stream = io.BytesIO(sample_xlsx_path.read_bytes())
    parser = XLSXParser()
    result = parser.parse(stream)

    assert result.is_fully_successful is True
    assert result.success_count == 3
