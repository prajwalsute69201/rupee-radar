"""Unit tests for the RFC 4180 CSV transaction exporter."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from src.models.transaction import Transaction, TransactionCategory
from src.reporting import CSVExporter, ExportFormat


def _make_transaction(
    *,
    txn_id: str = "tx-1",
    txn_date: date = date(2024, 1, 15),
    description: str = "SWIGGY ORDER",
    category: TransactionCategory = TransactionCategory.DINING,
    merchant: str | None = "Swiggy",
    amount: Decimal = Decimal("-450.00"),
    account: str | None = "HDFC-1234",
) -> Transaction:
    return Transaction(
        id=txn_id,
        date=txn_date,
        amount=amount,
        description=description,
        category=category,
        merchant=merchant,
        account=account,
    )


class TestCSVExporter:
    """CSV serialization, PII scrubbing, quoting, and privacy-guard tests."""

    def test_valid_export_two_transactions(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        txns = [
            _make_transaction(txn_id="tx-1", amount=Decimal("-450.00")),
            _make_transaction(
                txn_id="tx-2",
                txn_date=date(2024, 1, 16),
                description="SALARY CREDIT",
                category=TransactionCategory.INCOME,
                merchant=None,
                amount=Decimal("85000.00"),
                account=None,
            ),
        ]

        result = CSVExporter().export(txns)

        assert result.is_success is True
        assert result.is_empty is False
        assert result.format == ExportFormat.CSV
        assert result.filename.startswith("transactions_")
        assert result.filename.endswith(".csv")

        rows = list(csv.reader(io.StringIO(result.content)))
        assert len(rows) == 3
        assert rows[0] == ["date", "description", "category", "merchant", "amount", "account"]
        assert rows[1] == ["2024-01-15", "SWIGGY ORDER", "DINING", "Swiggy", "-450.00", "HDFC-1234"]
        assert rows[2] == ["2024-01-16", "SALARY CREDIT", "INCOME", "", "85000.00", ""]
        assert "₹" not in result.content

    def test_empty_transactions_returns_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        result = CSVExporter().export([])

        assert result.is_success is False
        assert result.is_empty is True
        assert result.error_message == "No transactions to export"

    def test_pii_scrubbed_by_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        txn = _make_transaction(description="UPI/user@ybl/Payment")
        result = CSVExporter().export([txn])

        assert result.is_success is True
        assert "[REDACTED_UPI]" in result.content
        assert "user@ybl" not in result.content

    def test_scrub_pii_false_preserves_raw_description(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        txn = _make_transaction(description="UPI/user@ybl/Payment")
        result = CSVExporter().export([txn], scrub_pii=False)

        assert result.is_success is True
        assert "UPI/user@ybl/Payment" in result.content

    def test_quoting_commas_and_newlines(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        txn = _make_transaction(description="Coffee, tea\nsnacks")
        result = CSVExporter().export([txn])

        assert result.is_success is True
        assert '"Coffee, tea\nsnacks"' in result.content
        parsed = list(csv.reader(io.StringIO(result.content)))
        assert parsed[1][1] == "Coffee, tea\nsnacks"

    def test_privacy_mode_blocks_export(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: True)
        result = CSVExporter().export([_make_transaction()])

        assert result.is_success is False
        assert result.is_empty is True
        assert result.content == ""
        assert "privacy mode" in (result.error_message or "").lower()
