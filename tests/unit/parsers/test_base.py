"""Unit tests for BaseParser abstract class and ParseResult/ParseError containers."""

from __future__ import annotations

from pathlib import Path
from typing import IO

import pytest
from pydantic import ValidationError

from src.models.transaction import Transaction
from src.parsers.base import BaseParser, ParseError, ParseResult


class DummyParser(BaseParser):
    """Minimal concrete parser implementation for contract testing."""

    name = "dummy"
    supported_extensions = frozenset({".dummy", ".dum"})

    def parse(self, source: Path | IO[str] | IO[bytes]) -> ParseResult:
        source_name = str(source) if isinstance(source, Path) else "stream"
        return ParseResult(transactions=[], errors=[], source=source_name)

    def _map_row(self, row: dict[str, str], row_number: int) -> Transaction | ParseError:
        return ParseError(row_number=row_number, message="dummy error")


def test_base_parser_cannot_be_instantiated_directly() -> None:
    """Verify BaseParser is an abstract class that cannot be directly instantiated."""
    with pytest.raises(TypeError, match="Can't instantiate abstract class"):
        BaseParser()  # type: ignore[abstract]


def test_dummy_parser_can_handle() -> None:
    """Verify can_handle respects supported_extensions."""
    parser = DummyParser()
    assert parser.can_handle(Path("report.dummy")) is True
    assert parser.can_handle(Path("REPORT.DUM")) is True
    assert parser.can_handle(Path("report.csv")) is False
    assert parser.can_handle(Path("report.xlsx")) is False


def test_parse_result_properties_empty() -> None:
    """Verify ParseResult properties on an empty result set."""
    res = ParseResult(transactions=[], errors=[], source="empty.csv")
    assert res.success_count == 0
    assert res.error_count == 0
    assert res.is_fully_successful is True
    assert res.is_partial is False


def test_parse_result_properties_success_only(sample_transaction: Transaction) -> None:
    """Verify ParseResult properties when all transactions succeed."""
    res = ParseResult(transactions=[sample_transaction], errors=[], source="file.csv")
    assert res.success_count == 1
    assert res.error_count == 0
    assert res.is_fully_successful is True
    assert res.is_partial is False


def test_parse_result_properties_partial(sample_transaction: Transaction) -> None:
    """Verify ParseResult properties when partial successes and errors co-exist."""
    err = ParseError(row_number=2, message="Invalid amount")
    res = ParseResult(transactions=[sample_transaction], errors=[err], source="file.csv")
    assert res.success_count == 1
    assert res.error_count == 1
    assert res.is_fully_successful is False
    assert res.is_partial is True


def test_parse_result_properties_failure_only() -> None:
    """Verify ParseResult properties when only errors occurred."""
    err = ParseError(row_number=1, message="Syntax error")
    res = ParseResult(transactions=[], errors=[err], source="file.csv")
    assert res.success_count == 0
    assert res.error_count == 1
    assert res.is_fully_successful is False
    assert res.is_partial is False


def test_parse_error_validation() -> None:
    """Verify ParseError fields, bounds, and immutability."""
    # Row 0 (file-level error) is valid
    err0 = ParseError(row_number=0, message="File corrupted")
    assert err0.row_number == 0
    assert err0.message == "File corrupted"
    assert err0.raw_data is None

    # Row 42 with raw_data is valid
    err42 = ParseError(
        row_number=42,
        message="Date missing",
        raw_data={"Col1": "Val1", "Col2": "Val2"},
    )
    assert err42.row_number == 42
    assert err42.raw_data == {"Col1": "Val1", "Col2": "Val2"}

    # Negative row_number rejected
    with pytest.raises(ValidationError):
        ParseError(row_number=-1, message="Negative row")

    # Empty message rejected
    with pytest.raises(ValidationError):
        ParseError(row_number=1, message="")

    # Immutability
    with pytest.raises(ValidationError):
        err0.message = "Changed"
