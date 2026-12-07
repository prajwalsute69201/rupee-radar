"""Integration tests for the parser pipeline and end-to-end data flow."""

from __future__ import annotations

import datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

from src.models.transaction import Transaction
from src.parsers.base import BaseParser
from src.parsers.csv_parser import CSVParser
from src.parsers.pdf_parser import PDFParser
from src.parsers.xlsx_parser import XLSXParser


def test_end_to_end_csv_pipeline(simple_csv_path: Path) -> None:
    """Verify end-to-end parsing of CSV into canonical Transaction models."""
    parser = CSVParser()
    result = parser.parse(simple_csv_path)

    assert result.is_fully_successful is True
    assert result.success_count == 3
    assert result.error_count == 0

    for txn in result.transactions:
        assert isinstance(txn, Transaction)
        assert isinstance(txn.date, datetime.date)
        assert isinstance(txn.amount, Decimal)
        assert len(txn.description) > 0
        assert txn.id.startswith("txn_") or len(txn.id) >= 16


def test_cross_parser_consistency(tmp_path: Path) -> None:
    """Verify CSVParser and XLSXParser produce equivalent canonical Transaction models for identical inputs."""
    data = [
        ("2024-01-15", "Swiggy Bangalore", "-450.00"),
        ("2024-01-16", "Salary Credit", "85000.00"),
        ("2024-01-17", "Amazon India", "-1299.50"),
    ]

    # 1. Write CSV
    csv_file = tmp_path / "dataset.csv"
    csv_content = "Date,Description,Amount\n" + "\n".join(
        f"{d},{desc},{amt}" for d, desc, amt in data
    )
    csv_file.write_text(csv_content, encoding="utf-8")

    # 2. Write XLSX
    xlsx_file = tmp_path / "dataset.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Date", "Description", "Amount"])
    for d_str, desc, amt_str in data:
        ws.append([d_str, desc, amt_str])
    wb.save(xlsx_file)
    wb.close()

    # 3. Parse both
    csv_parser = CSVParser()
    xlsx_parser = XLSXParser()

    csv_result = csv_parser.parse(csv_file)
    xlsx_result = xlsx_parser.parse(xlsx_file)

    assert csv_result.is_fully_successful is True
    assert xlsx_result.is_fully_successful is True
    assert csv_result.success_count == xlsx_result.success_count == 3

    # 4. Compare transactions row by row
    for csv_t, xlsx_t in zip(csv_result.transactions, xlsx_result.transactions, strict=True):
        assert csv_t.date == xlsx_t.date
        assert csv_t.description == xlsx_t.description
        assert csv_t.amount == xlsx_t.amount
        assert csv_t.is_expense == xlsx_t.is_expense
        assert csv_t.category == xlsx_t.category


def test_batch_failure_isolation(
    simple_csv_path: Path,
    malformed_csv_path: Path,
    empty_csv_path: Path,
    tmp_path: Path,
) -> None:
    """Verify that in a batch pipeline, failures in corrupt/malformed files do not disrupt valid files."""
    # Create a corrupted file
    corrupt_file = tmp_path / "corrupted.xlsx"
    corrupt_file.write_bytes(b"garbage not an excel or csv file")

    parsers: list[BaseParser] = [CSVParser(), XLSXParser(), PDFParser()]
    batch_files = [simple_csv_path, malformed_csv_path, corrupt_file, empty_csv_path]

    total_transactions: list[Transaction] = []
    total_errors_count = 0
    file_results: dict[str, tuple[int, int]] = {}

    for file_path in batch_files:
        # Find matching parser
        active_parser = next((p for p in parsers if p.can_handle(file_path)), None)
        assert active_parser is not None, f"No parser registered for {file_path.name}"

        res = active_parser.parse(file_path)
        file_results[file_path.name] = (res.success_count, res.error_count)
        total_transactions.extend(res.transactions)
        total_errors_count += res.error_count

    # 1. simple.csv: 3 valid transactions, 0 errors
    assert file_results[simple_csv_path.name] == (3, 0)

    # 2. malformed.csv: 2 valid transactions, 1 error
    assert file_results[malformed_csv_path.name] == (2, 1)

    # 3. corrupted.xlsx: 0 valid transactions, 1 error
    assert file_results[corrupt_file.name] == (0, 1)

    # 4. empty.csv: 0 valid transactions, 0 errors
    assert file_results[empty_csv_path.name] == (0, 0)

    # Aggregated results
    assert len(total_transactions) == 5
    assert total_errors_count == 2
