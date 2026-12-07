"""Shared test fixtures and configuration for rupee-radar test suite."""

from __future__ import annotations

import importlib.util
from datetime import date as dt_date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from src.models.transaction import Transaction, TransactionCategory
from src.parsers.base import ParseResult

HAS_FPDF = importlib.util.find_spec("fpdf") is not None


@pytest.fixture
def fixtures_dir() -> Path:
    """Return the absolute path to the static test fixtures directory."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def simple_csv_path(fixtures_dir: Path) -> Path:
    """Return path to simple valid CSV fixture."""
    return fixtures_dir / "csv" / "simple.csv"


@pytest.fixture
def preamble_csv_path(fixtures_dir: Path) -> Path:
    """Return path to CSV fixture with preamble rows."""
    return fixtures_dir / "csv" / "preamble.csv"


@pytest.fixture
def malformed_csv_path(fixtures_dir: Path) -> Path:
    """Return path to CSV fixture with a malformed row."""
    return fixtures_dir / "csv" / "malformed.csv"


@pytest.fixture
def tsv_sample_path(fixtures_dir: Path) -> Path:
    """Return path to tab-separated TSV fixture."""
    return fixtures_dir / "csv" / "tsv_sample.tsv"


@pytest.fixture
def empty_csv_path(fixtures_dir: Path) -> Path:
    """Return path to empty CSV fixture."""
    return fixtures_dir / "csv" / "empty.csv"


@pytest.fixture
def sample_transaction() -> Transaction:
    """Return a standard canonical Transaction instance."""
    return Transaction(
        id="txn_test_1234567890abcdef",
        date=dt_date(2024, 1, 15),
        amount=Decimal("-450.00"),
        description="Swiggy Bangalore",
        category=TransactionCategory.DINING,
        merchant="Swiggy",
        account="HDFC_1234",
    )


@pytest.fixture
def sample_parse_result(sample_transaction: Transaction) -> ParseResult:
    """Return a successful ParseResult containing a single Transaction."""
    return ParseResult(
        transactions=[sample_transaction],
        errors=[],
        source="simple.csv",
    )


@pytest.fixture
def sample_xlsx_path(tmp_path: Path) -> Path:
    """Create a temporary valid Excel (.xlsx) file with financial transactions."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Transactions"

    # Write headers and rows
    ws.append(["Date", "Description", "Amount", "Balance"])
    ws.append([dt_date(2024, 1, 15), "Swiggy Bangalore", -450.00, 84550.00])
    ws.append([dt_date(2024, 1, 16), "Salary Credit", 85000.00, 169550.00])
    ws.append([dt_date(2024, 1, 17), "Amazon India", -1299.50, 168250.50])

    file_path = tmp_path / "sample_statement.xlsx"
    wb.save(file_path)
    wb.close()
    return file_path


@pytest.fixture
def sample_pdf_path(tmp_path: Path) -> Path:
    """Create a temporary text-layer PDF bank statement using fpdf2."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)

    # Title / Metadata
    pdf.cell(190, 8, "HDFC Bank Statement", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(190, 8, "Account: 1234567890", new_x="LMARGIN", new_y="NEXT")

    # Table Header
    pdf.cell(35, 8, "Date", border=0)
    pdf.cell(75, 8, "Description", border=0)
    pdf.cell(40, 8, "Amount", border=0)
    pdf.cell(40, 8, "Balance", border=0, new_x="LMARGIN", new_y="NEXT")

    # Transactions
    pdf.cell(35, 8, "15/01/2024", border=0)
    pdf.cell(75, 8, "Swiggy Bangalore", border=0)
    pdf.cell(40, 8, "-450.00", border=0)
    pdf.cell(40, 8, "84550.00", border=0, new_x="LMARGIN", new_y="NEXT")

    pdf.cell(35, 8, "16/01/2024", border=0)
    pdf.cell(75, 8, "Salary Credit", border=0)
    pdf.cell(40, 8, "85000.00", border=0)
    pdf.cell(40, 8, "169550.00", border=0, new_x="LMARGIN", new_y="NEXT")

    file_path = tmp_path / "sample_statement.pdf"
    pdf.output(str(file_path))
    return file_path


@pytest.fixture
def scanned_pdf_path(tmp_path: Path) -> Path:
    """Create a temporary blank PDF simulating an image-only / scanned PDF without text layer."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    # No text written
    file_path = tmp_path / "scanned_statement.pdf"
    pdf.output(str(file_path))
    return file_path
