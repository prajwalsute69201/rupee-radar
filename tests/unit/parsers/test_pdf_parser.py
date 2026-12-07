"""Unit tests for concrete PDFParser with text-layer extraction."""

from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest

from src.parsers.pdf_parser import PDFParser

HAS_FPDF = importlib.util.find_spec("fpdf") is not None


def test_pdf_parser_can_handle() -> None:
    """Verify PDFParser can_handle checks extensions correctly."""
    parser = PDFParser()
    assert parser.can_handle(Path("statement.pdf")) is True
    assert parser.can_handle(Path("statement.PDF")) is True
    assert parser.can_handle(Path("statement.csv")) is False
    assert parser.can_handle(Path("statement.xlsx")) is False


@pytest.mark.pdf
def test_pdf_parser_text_layer_statement(sample_pdf_path: Path) -> None:
    """Verify parsing a text-layer PDF bank statement."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    parser = PDFParser()
    result = parser.parse(sample_pdf_path)

    assert result.is_fully_successful is True
    assert result.success_count >= 2
    assert result.error_count == 0

    descriptions = [t.description for t in result.transactions]
    assert any("Swiggy Bangalore" in d for d in descriptions)
    assert any("Salary Credit" in d for d in descriptions)


@pytest.mark.pdf
def test_pdf_parser_scanned_pdf_rejection(scanned_pdf_path: Path) -> None:
    """Verify scanned or image-only PDF without text layer fails loudly at row 0."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    parser = PDFParser()
    result = parser.parse(scanned_pdf_path)

    assert result.is_fully_successful is False
    assert result.success_count == 0
    assert result.error_count == 1
    assert result.errors[0].row_number == 0
    assert "scanned" in result.errors[0].message.lower()


@pytest.mark.pdf
def test_pdf_parser_debit_credit_columns(tmp_path: Path) -> None:
    """Verify statements with split Debit and Credit columns correctly assign signs."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)

    # Header
    pdf.cell(30, 8, "Date", border=0)
    pdf.cell(60, 8, "Description", border=0)
    pdf.cell(30, 8, "Debit", border=0)
    pdf.cell(30, 8, "Credit", border=0)
    pdf.cell(30, 8, "Balance", border=0, new_x="LMARGIN", new_y="NEXT")

    # Row 1: Debit (expense)
    pdf.cell(30, 8, "15/01/2024", border=0)
    pdf.cell(60, 8, "Dinner Swiggy", border=0)
    pdf.cell(30, 8, "450.00", border=0)
    pdf.cell(30, 8, "-", border=0)
    pdf.cell(30, 8, "99550.00", border=0, new_x="LMARGIN", new_y="NEXT")

    # Row 2: Credit (income)
    pdf.cell(30, 8, "16/01/2024", border=0)
    pdf.cell(60, 8, "Consulting Fee", border=0)
    pdf.cell(30, 8, "-", border=0)
    pdf.cell(30, 8, "25000.00", border=0)
    pdf.cell(30, 8, "124550.00", border=0, new_x="LMARGIN", new_y="NEXT")

    file_path = tmp_path / "debit_credit.pdf"
    pdf.output(str(file_path))

    parser = PDFParser()
    result = parser.parse(file_path)

    assert result.is_fully_successful is True
    assert result.success_count == 2
    # Verify expense is negative, credit is positive
    t_debit = next(t for t in result.transactions if "Swiggy" in t.description)
    t_credit = next(t for t in result.transactions if "Consulting" in t.description)

    assert t_debit.amount == Decimal("-450.00")
    assert t_debit.is_expense is True
    assert t_credit.amount == Decimal("25000.00")
    assert t_credit.is_expense is False


@pytest.mark.pdf
def test_pdf_parser_corrupt_file(tmp_path: Path) -> None:
    """Verify corrupted PDF generates row 0 ParseError without crashing."""
    corrupt_file = tmp_path / "corrupt.pdf"
    corrupt_file.write_bytes(b"%PDF-1.4 not a real valid pdf stream trailer << >>")

    parser = PDFParser()
    result = parser.parse(corrupt_file)

    assert result.is_fully_successful is False
    assert result.error_count == 1
    assert result.errors[0].row_number == 0
    assert "Cannot open PDF" in result.errors[0].message


def test_pdf_page_ranges_helper() -> None:
    """Verify _parse_page_ranges utility handles ranges and single pages."""
    from src.parsers.pdf_parser import _parse_page_ranges

    assert _parse_page_ranges("1-3,5", 5) == [0, 1, 2, 4]
    assert _parse_page_ranges("2", 3) == [1]
    assert _parse_page_ranges("", 3) == []


def test_pdf_header_canonical_mapping() -> None:
    """Verify _map_header_text_to_canonical maps aliases accurately."""
    from src.parsers.pdf_parser import _map_header_text_to_canonical

    assert _map_header_text_to_canonical("Transaction Date") == "date"
    assert _map_header_text_to_canonical("Particulars") == "description"
    assert _map_header_text_to_canonical("Withdrawal") == "debit"
    assert _map_header_text_to_canonical("Deposit") == "credit"
    assert _map_header_text_to_canonical("Balance") == "balance"
    assert _map_header_text_to_canonical("Category") == "category"
    assert _map_header_text_to_canonical("Account") == "account"
    assert _map_header_text_to_canonical("Merchant") == "merchant"
    assert _map_header_text_to_canonical("Unrecognized Column") is None


@pytest.mark.pdf
def test_pdf_parser_both_debit_and_credit(tmp_path: Path) -> None:
    """Verify when both debit and credit values exist on the same line, net is calculated."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)

    # Header
    pdf.cell(30, 8, "Date", border=0)
    pdf.cell(60, 8, "Description", border=0)
    pdf.cell(30, 8, "Debit", border=0)
    pdf.cell(30, 8, "Credit", border=0)
    pdf.cell(30, 8, "Balance", border=0, new_x="LMARGIN", new_y="NEXT")

    # Row with both debit 100.00 and credit 500.00 (net +400.00)
    pdf.cell(30, 8, "15/01/2024", border=0)
    pdf.cell(60, 8, "Adjustment", border=0)
    pdf.cell(30, 8, "100.00", border=0)
    pdf.cell(30, 8, "500.00", border=0)
    pdf.cell(30, 8, "100400.00", border=0, new_x="LMARGIN", new_y="NEXT")

    file_path = tmp_path / "both_debit_credit.pdf"
    pdf.output(str(file_path))

    parser = PDFParser(pages="1")
    result = parser.parse(file_path)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert result.transactions[0].amount == Decimal("400.00")


@pytest.mark.pdf
def test_pdf_parser_multiline_continuation(tmp_path: Path) -> None:
    """Verify multi-line transaction description continuation."""
    if not HAS_FPDF:
        pytest.skip("fpdf2 is not installed")

    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)

    # Header
    pdf.cell(30, 8, "Date", border=0)
    pdf.cell(80, 8, "Description", border=0)
    pdf.cell(30, 8, "Amount", border=0)
    pdf.cell(30, 8, "Balance", border=0, new_x="LMARGIN", new_y="NEXT")

    # Transaction Line
    pdf.cell(30, 8, "15/01/2024", border=0)
    pdf.cell(80, 8, "Swiggy Bangalore Order", border=0)
    pdf.cell(30, 8, "-450.00", border=0)
    pdf.cell(30, 8, "99550.00", border=0, new_x="LMARGIN", new_y="NEXT")

    # Continuation Line (no date, no amount)
    pdf.cell(30, 8, "", border=0)
    pdf.cell(80, 8, "Order Ref #123456789", border=0)
    pdf.cell(30, 8, "", border=0)
    pdf.cell(30, 8, "", border=0, new_x="LMARGIN", new_y="NEXT")

    file_path = tmp_path / "multiline.pdf"
    pdf.output(str(file_path))

    parser = PDFParser()
    result = parser.parse(file_path)

    assert result.is_fully_successful is True
    assert result.success_count == 1
    assert "Order Ref #123456789" in result.transactions[0].description
