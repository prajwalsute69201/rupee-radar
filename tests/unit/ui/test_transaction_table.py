"""Unit tests for the editable transaction data grid component."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd

from src.models.transaction import Transaction, TransactionCategory
from src.security.pii_scrubber import PIIScrubber, ScrubResult
from src.ui.components import EditResult, TransactionTable


def _make_transaction(
    *,
    txn_id: str = "txn-1",
    txn_date: date = date(2024, 1, 15),
    amount: Decimal = Decimal("-450.00"),
    description: str = "UPI/swiggy@okaxis/Dinner",
    category: TransactionCategory = TransactionCategory.OTHER,
    merchant: str | None = "Swiggy",
    account: str | None = "HDFC-1234",
    notes: str | None = None,
) -> Transaction:
    return Transaction(
        id=txn_id,
        date=txn_date,
        amount=amount,
        description=description,
        category=category,
        merchant=merchant,
        account=account,
        notes=notes,
    )


class TestTransactionTable:
    """Session-state management, PII scrubbing, diffing, and validation tests."""

    def test_empty_transactions_shows_info_and_returns_none(self) -> None:
        table = TransactionTable()
        fake_state: dict[str, Any] = {}
        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch("src.ui.components.transaction_table.st.info") as mock_info,
            patch("src.ui.components.transaction_table.st.data_editor") as mock_editor,
        ):
            result = table.render([])

        assert result is None
        mock_info.assert_called_once()
        mock_editor.assert_not_called()

    def test_session_state_initialized_and_descriptions_scrubbed(self) -> None:
        raw_txn = _make_transaction(description="UPI/user@okaxis/Payment")
        mock_scrubber = MagicMock(spec=PIIScrubber)
        mock_scrubber.scrub.return_value = ScrubResult(
            text="UPI/[REDACTED_UPI]/Payment",
            redaction_count=1,
            redacted_types={"UPI_VPA": 1},
            is_clean=False,
        )
        table = TransactionTable(scrubber=mock_scrubber)
        fake_state: dict[str, Any] = {}

        def _echo_editor(df: pd.DataFrame, **_kwargs: Any) -> pd.DataFrame:
            return df.copy()

        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch(
                "src.ui.components.transaction_table.st.data_editor",
                side_effect=_echo_editor,
            ) as mock_editor,
            patch(
                "src.ui.components.transaction_table.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ),
            patch("src.ui.components.transaction_table.st.button", return_value=False),
        ):
            result = table.render([raw_txn])

        assert result is None
        assert "txn-table_df" in fake_state
        passed_df: pd.DataFrame = mock_editor.call_args.args[0]
        assert passed_df.iloc[0]["description"] == "UPI/[REDACTED_UPI]/Payment"
        assert "user@okaxis" not in passed_df.iloc[0]["description"]

    def test_save_with_no_changes_returns_zero_changed_count(self) -> None:
        txn = _make_transaction()
        table = TransactionTable()
        fake_state: dict[str, Any] = {}

        def _echo_editor(df: pd.DataFrame, **_kwargs: Any) -> pd.DataFrame:
            return df.copy()

        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch(
                "src.ui.components.transaction_table.st.data_editor",
                side_effect=_echo_editor,
            ),
            patch(
                "src.ui.components.transaction_table.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ),
            patch("src.ui.components.transaction_table.st.button", return_value=True),
        ):
            result = table.render([txn])

        assert isinstance(result, EditResult)
        assert result.is_success is True
        assert result.changed_count == 0
        assert result.updated_transactions == [txn]

    def test_save_with_category_change_updates_via_model_copy(self) -> None:
        txn = _make_transaction(
            txn_id="txn-42",
            txn_date=date(2024, 2, 10),
            amount=Decimal("-799.50"),
            category=TransactionCategory.OTHER,
        )
        table = TransactionTable()
        fake_state: dict[str, Any] = {}

        def _edit_category(df: pd.DataFrame, **_kwargs: Any) -> pd.DataFrame:
            edited = df.copy()
            edited.loc[0, "category"] = TransactionCategory.DINING.value
            return edited

        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch(
                "src.ui.components.transaction_table.st.data_editor",
                side_effect=_edit_category,
            ),
            patch(
                "src.ui.components.transaction_table.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ),
            patch("src.ui.components.transaction_table.st.button", return_value=True),
        ):
            result = table.render([txn])

        assert result is not None
        assert result.is_success is True
        assert result.changed_count == 1
        updated = result.updated_transactions[0]
        assert updated.category == TransactionCategory.DINING
        assert updated.date == date(2024, 2, 10)
        assert updated.amount == Decimal("-799.50")
        assert updated.account == "HDFC-1234"
        # Original object remains frozen/unmodified
        assert txn.category == TransactionCategory.OTHER
        # Baseline DataFrame in session_state reflects the saved edit
        assert fake_state["txn-table_df"].iloc[0]["category"] == "DINING"

    def test_save_with_invalid_category_returns_errors_and_preserves_baseline(self) -> None:
        txn = _make_transaction(txn_id="txn-99", category=TransactionCategory.OTHER)
        table = TransactionTable()
        fake_state: dict[str, Any] = {}

        def _edit_invalid_cat(df: pd.DataFrame, **_kwargs: Any) -> pd.DataFrame:
            edited = df.copy()
            edited.loc[0, "category"] = "NOT_A_VALID_CATEGORY"
            return edited

        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch(
                "src.ui.components.transaction_table.st.data_editor",
                side_effect=_edit_invalid_cat,
            ),
            patch(
                "src.ui.components.transaction_table.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ),
            patch("src.ui.components.transaction_table.st.button", return_value=True),
            patch("src.ui.components.transaction_table.st.error") as mock_error,
        ):
            result = table.render([txn])

        assert result is not None
        assert result.is_success is False
        assert len(result.errors) == 1
        assert "txn-99" in result.errors[0]
        mock_error.assert_called_once()
        # Baseline was not overwritten with invalid value
        assert fake_state["txn-table_df"].iloc[0]["category"] == "OTHER"

    def test_merchant_cleared_sets_none(self) -> None:
        txn = _make_transaction(merchant="Swiggy")
        table = TransactionTable()
        fake_state: dict[str, Any] = {}

        def _clear_merchant(df: pd.DataFrame, **_kwargs: Any) -> pd.DataFrame:
            edited = df.copy()
            edited.loc[0, "merchant"] = ""
            return edited

        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch(
                "src.ui.components.transaction_table.st.data_editor",
                side_effect=_clear_merchant,
            ),
            patch(
                "src.ui.components.transaction_table.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ),
            patch("src.ui.components.transaction_table.st.button", return_value=True),
        ):
            result = table.render([txn])

        assert result is not None
        assert result.is_success is True
        assert result.changed_count == 1
        assert result.updated_transactions[0].merchant is None

    def test_empty_description_preserves_original(self) -> None:
        txn = _make_transaction(description="SWIGGY ORDER 123")
        table = TransactionTable()
        fake_state: dict[str, Any] = {}

        def _clear_description(df: pd.DataFrame, **_kwargs: Any) -> pd.DataFrame:
            edited = df.copy()
            edited.loc[0, "description"] = ""
            return edited

        with (
            patch("src.ui.components.transaction_table.st.session_state", fake_state),
            patch(
                "src.ui.components.transaction_table.st.data_editor",
                side_effect=_clear_description,
            ),
            patch(
                "src.ui.components.transaction_table.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ),
            patch("src.ui.components.transaction_table.st.button", return_value=True),
        ):
            result = table.render([txn])

        assert result is not None
        assert result.is_success is True
        assert result.updated_transactions[0].description == "SWIGGY ORDER 123"
