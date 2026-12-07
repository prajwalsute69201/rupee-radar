"""Unit tests for the deterministic synthetic Indian bank statement generator."""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from data.generator import GeneratedStatement, GenerationProfile, generate_statement
from data.generator.generate_synthetic_data import main as cli_main
from data.generator.profiles import PROFILES
from src.parsers.csv_parser import CSVParser


def _parse_raw_data_rows(csv_content: str) -> list[list[str]]:
    """Return data rows (excluding preamble and header) from generated CSV text."""
    text = csv_content.lstrip("\ufeff")
    rows = [r for r in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in r)]
    header_idx = next(
        idx for idx, r in enumerate(rows) if r == ["Date", "Description", "Amount", "Account"]
    )
    return rows[header_idx + 1 :]


class TestSyntheticDataGenerator:
    """Determinism, schema validation, Indian rail patterns, and CSVParser tests."""

    def test_determinism_same_seed_identical_bytes(self) -> None:
        profile = PROFILES["salaried_urban"]
        ref = date(2026, 1, 15)

        stmt1 = generate_statement(profile, reference_date=ref)
        stmt2 = generate_statement(profile, reference_date=ref)

        assert isinstance(stmt1, GeneratedStatement)
        assert stmt1.csv_content == stmt2.csv_content
        assert stmt1.row_count == stmt2.row_count
        assert stmt1.expected_categories == stmt2.expected_categories

    def test_different_seeds_produce_different_content(self) -> None:
        p1 = PROFILES["salaried_urban"].model_copy(update={"seed": 42})
        p2 = PROFILES["salaried_urban"].model_copy(update={"seed": 99})
        ref = date(2026, 1, 15)

        stmt1 = generate_statement(p1, reference_date=ref)
        stmt2 = generate_statement(p2, reference_date=ref)

        assert stmt1.csv_content != stmt2.csv_content

    def test_row_count_exceeds_400_for_12_months(self) -> None:
        stmt = generate_statement(PROFILES["salaried_urban"], reference_date=date(2026, 1, 15))
        assert stmt.row_count > 400
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        assert len(data_rows) == stmt.row_count

    def test_salary_present_every_month(self) -> None:
        stmt = generate_statement(PROFILES["salaried_urban"], reference_date=date(2026, 1, 15))
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        salary_rows = [
            r for r in data_rows if "SALARY CREDIT" in r[1] and Decimal(r[2]) == Decimal("85000.00")
        ]
        assert len(salary_rows) == 12

    def test_freelancer_skips_fixed_salary_and_generates_irregular_credits(self) -> None:
        stmt = generate_statement(PROFILES["freelancer"], reference_date=date(2026, 1, 15))
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        assert not any("SALARY CREDIT" in r[1] for r in data_rows)
        consulting_rows = [r for r in data_rows if "CONSULTING INVOICE" in r[1]]
        assert len(consulting_rows) >= 24

    def test_nach_lic_umrn_consistent_12_times(self) -> None:
        stmt = generate_statement(PROFILES["salaried_urban"], reference_date=date(2026, 1, 15))
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        lic_rows = [r for r in data_rows if "LIC OF INDIA PREMIUM" in r[1]]
        assert len(lic_rows) == 12
        umrns = {
            re.search(r"NACH DR ([A-Z0-9]{20}) LIC OF INDIA PREMIUM", r[1]).group(1)  # type: ignore[union-attr]
            for r in lic_rows
        }
        assert len(umrns) == 1

    def test_refunds_present_when_enabled(self) -> None:
        stmt = generate_statement(PROFILES["salaried_urban"], reference_date=date(2026, 1, 15))
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        refund_rows = [r for r in data_rows if "REFUND" in r[1] and Decimal(r[2]) > Decimal("0")]
        assert len(refund_rows) >= 3

    def test_internal_transfers_paired_with_opposite_signs(self) -> None:
        stmt = generate_statement(PROFILES["salaried_urban"], reference_date=date(2026, 1, 15))
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        out_transfers = [r for r in data_rows if "SELF TRANSFER TO WALLET" in r[1]]
        in_transfers = [r for r in data_rows if "SELF TRANSFER FROM SAVINGS" in r[1]]
        assert len(out_transfers) == 12
        assert len(in_transfers) == 12
        assert all(Decimal(r[2]) == Decimal("-5000.00") for r in out_transfers)
        assert all(Decimal(r[2]) == Decimal("5000.00") for r in in_transfers)

    def test_date_format_iso_override(self) -> None:
        profile = PROFILES["salaried_urban"].model_copy(update={"date_format": "%Y-%m-%d"})
        stmt = generate_statement(profile, reference_date=date(2026, 1, 15))
        data_rows = _parse_raw_data_rows(stmt.csv_content)
        iso_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
        assert all(iso_re.match(r[0]) for r in data_rows)

    def test_preamble_and_bom_present(self) -> None:
        stmt = generate_statement(PROFILES["salaried_urban"], reference_date=date(2026, 1, 15))
        assert stmt.csv_content.startswith("\ufeff")
        text_no_bom = stmt.csv_content.lstrip("\ufeff")
        first_lines = text_no_bom.splitlines()[:4]
        assert first_lines[0] == "Account Holder: SYNTHETIC USER"
        assert first_lines[1] == "Account Number: XXXXXXXXXXXX"
        assert first_lines[2].startswith("Statement Period:")

    def test_profile_validation_errors(self) -> None:
        with pytest.raises(ValidationError):
            GenerationProfile(
                name="bad_shares",
                upi_share=0.5,
                pos_share=0.5,
                neft_share=0.5,
                nach_share=0.5,
            )

        with pytest.raises(ValidationError):
            GenerationProfile(name="bad_months", months=0)

    def test_generated_csv_parses_with_zero_errors(self, tmp_path: Path) -> None:
        for profile_name in ("salaried_urban", "salaried_small_city", "freelancer"):
            stmt = generate_statement(PROFILES[profile_name], reference_date=date(2026, 1, 15))
            csv_path = tmp_path / f"{profile_name}.csv"
            csv_path.write_text(stmt.csv_content, encoding="utf-8")

            parsed = CSVParser().parse(csv_path)
            assert len(parsed.transactions) == stmt.row_count
            assert len(parsed.errors) == 0

            # Verify no duplicate IDs and valid Counter consistency
            assert len(Counter(t.id for t in parsed.transactions)) == stmt.row_count

    def test_cli_generates_csv_and_xlsx(self, tmp_path: Path) -> None:
        csv_out = tmp_path / "out.csv"
        xlsx_out = tmp_path / "out.xlsx"

        exit_csv = cli_main(
            [
                "--profile",
                "salaried_urban",
                "--months",
                "6",
                "--seed",
                "42",
                "--output",
                str(csv_out),
            ]
        )
        assert exit_csv == 0
        assert csv_out.exists()
        assert csv_out.read_text(encoding="utf-8").startswith("\ufeffAccount Holder:")

        exit_xlsx = cli_main(
            [
                "--profile",
                "salaried_small_city",
                "--months",
                "3",
                "--seed",
                "7",
                "--format",
                "xlsx",
                "--output",
                str(xlsx_out),
            ]
        )
        assert exit_xlsx == 0
        assert xlsx_out.exists()
        assert xlsx_out.read_bytes().startswith(b"PK\x03\x04")
