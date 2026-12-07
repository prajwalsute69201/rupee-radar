"""Editable transaction data grid component for Streamlit.

Renders categorized transactions inside ``st.data_editor``, masks PII in
descriptions via :class:`~src.security.pii_scrubber.PIIScrubber` prior to
display, and validates/applies batch user corrections back into immutable
:class:`~src.models.transaction.Transaction` models.

Design Principles
-----------------
- **Reconciliation integrity:** ``id``, ``date``, ``amount``, and ``account``
  are non-editable; only ``category``, ``merchant``, ``description``, and
  ``notes`` can be corrected by the user.
- **PII-safe display:** Raw transaction narrations are scrubbed with
  :class:`PIIScrubber` before entering the editor DataFrame. Note that if a
  user edits a scrubbed description, the edited text becomes the new canonical
  value rather than modifying any discarded raw PII.
- **Batch save with session-state baseline:** Edits are committed explicitly via
  a ``Save changes`` button and diffed against ``st.session_state[f"{key}_df"]``.
  Callers handling multiple grids on one page must supply unique ``key`` values.
- **Immutable model updates:** Uses ``Transaction.model_copy(update=...)`` so
  input transaction lists are never mutated in place.

Note on Formatting & Scaling
----------------------------
``st.column_config.NumberColumn`` uses Python-style ``format="₹%.2f"`` for
in-grid editing convenience rather than Indian lakh/crore grouping (which is
enforced via :func:`format_inr` in KPI cards and Plotly hover labels).
Pagination is deferred as a future enhancement; ``max_height`` provides
vertical scrolling, and DataFrame-level diffing is sufficient for typical
statement sizes (``page_size=50`` guidance).

Integration Contract (``src/ui/app.py``)
----------------------------------------
Downstream wiring passes session transactions into :meth:`TransactionTable.render`
and triggers analytics recomputation when edits succeed::

    if "transactions" in st.session_state:
        table = TransactionTable()
        edit_result = table.render(st.session_state["transactions"])
        if edit_result is not None and edit_result.is_success:
            st.session_state["transactions"] = edit_result.updated_transactions
            st.success(f"Updated {edit_result.changed_count} transactions.")
            # Re-run analytics with updated transactions (Task 8.6+)
"""

from __future__ import annotations

from typing import Any, Literal

import pandas as pd
import streamlit as st
from pydantic import BaseModel, ConfigDict, Field

from src.models.transaction import Transaction, TransactionCategory
from src.security.pii_scrubber import PIIScrubber


class TransactionTableConfig(BaseModel):
    """Configuration options controlling editable transaction grid behavior.

    Attributes:
        page_size: Target page-size hint for large statements (future pagination).
        editable_columns: Subset of columns editable by the user.
        show_scrollbar: Whether to enable internal vertical scrolling.
        max_height: Maximum grid height in pixels before scrolling engages.
    """

    model_config = ConfigDict(frozen=True)

    page_size: int = 50
    editable_columns: list[str] = Field(
        default_factory=lambda: ["category", "merchant", "description", "notes"]
    )
    show_scrollbar: bool = True
    max_height: int = 600


class EditResult(BaseModel):
    """Immutable outcome returned when the user commits grid edits."""

    model_config = ConfigDict(frozen=True)

    updated_transactions: list[Transaction]
    changed_count: int
    errors: list[str] = Field(default_factory=list)

    @property
    def is_success(self) -> bool:
        """Return ``True`` if validation produced zero errors."""
        return len(self.errors) == 0


def _normalize_optional_text(value: Any) -> str | None:
    """Convert cell values (None, NaN, blank strings) to ``None`` or stripped str."""
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text if text else None


def _normalize_category_text(value: Any) -> str:
    """Convert a category cell value into a stripped string (or empty string)."""
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


class TransactionTable:
    """PII-safe, session-state-backed editable transaction grid for Streamlit."""

    def __init__(
        self,
        config: TransactionTableConfig | None = None,
        scrubber: PIIScrubber | None = None,
    ) -> None:
        """Initialize the transaction grid renderer.

        Args:
            config: Optional :class:`TransactionTableConfig` overrides.
            scrubber: Optional :class:`PIIScrubber` used to redact descriptions
                before rendering. Defaults to a standard ``PIIScrubber()``.
        """
        self._config = config if config is not None else TransactionTableConfig()
        self._scrubber = scrubber if scrubber is not None else PIIScrubber()

    @property
    def config(self) -> TransactionTableConfig:
        """Return the active :class:`TransactionTableConfig`."""
        return self._config

    def _build_dataframe(self, transactions: list[Transaction]) -> pd.DataFrame:
        """Construct the initial display DataFrame with scrubbed descriptions."""
        rows = [
            {
                "id": txn.id,
                "date": txn.date,
                "amount": float(txn.amount),
                "description": self._scrubber.scrub(txn.description).text,
                "category": txn.category.value,
                "merchant": txn.merchant if txn.merchant is not None else "",
                "notes": txn.notes if txn.notes is not None else "",
            }
            for txn in transactions
        ]
        return pd.DataFrame(rows)

    def _diff_and_validate(
        self,
        baseline_df: pd.DataFrame,
        edited_df: pd.DataFrame,
        original_transactions: list[Transaction],
    ) -> EditResult:
        """Diff edited rows against the saved baseline and validate changes."""
        by_id: dict[str, Transaction] = {txn.id: txn for txn in original_transactions}
        baseline_by_id: dict[str, pd.Series] = {
            str(row["id"]): row for _, row in baseline_df.iterrows()
        }
        edited_by_id: dict[str, pd.Series] = {
            str(row["id"]): row for _, row in edited_df.iterrows()
        }

        updated_transactions: list[Transaction] = []
        errors: list[str] = []
        changed_count = 0

        for original in original_transactions:
            row_id = original.id
            base_row = baseline_by_id.get(row_id)
            edit_row = edited_by_id.get(row_id)

            if base_row is None or edit_row is None or row_id not in by_id:
                updated_transactions.append(original)
                continue

            base_cat = _normalize_category_text(base_row.get("category"))
            edit_cat = _normalize_category_text(edit_row.get("category"))

            base_merchant = _normalize_optional_text(base_row.get("merchant"))
            edit_merchant = _normalize_optional_text(edit_row.get("merchant"))

            base_desc = _normalize_optional_text(base_row.get("description"))
            edit_desc = _normalize_optional_text(edit_row.get("description"))

            base_notes = _normalize_optional_text(base_row.get("notes"))
            edit_notes = _normalize_optional_text(edit_row.get("notes"))

            row_changed = (
                edit_cat != base_cat
                or edit_merchant != base_merchant
                or edit_desc != base_desc
                or edit_notes != base_notes
            )

            if not row_changed:
                updated_transactions.append(original)
                continue

            # Validate category membership against TransactionCategory enum.
            if not edit_cat:
                errors.append(f"Row {row_id}: category is required")
                updated_transactions.append(original)
                continue

            try:
                new_category = TransactionCategory(edit_cat)
            except ValueError:
                errors.append(f"Row {row_id}: invalid category '{edit_cat}'")
                updated_transactions.append(original)
                continue

            updates: dict[str, Any] = {}
            if edit_cat != base_cat:
                updates["category"] = new_category
            if edit_merchant != base_merchant:
                updates["merchant"] = edit_merchant
            if edit_desc != base_desc and edit_desc is not None:
                # Preserve original description if the user cleared it to empty string.
                updates["description"] = edit_desc
            if edit_notes != base_notes:
                updates["notes"] = edit_notes

            if updates:
                updated_transactions.append(original.model_copy(update=updates))
                changed_count += 1
            else:
                updated_transactions.append(original)

        return EditResult(
            updated_transactions=updated_transactions,
            changed_count=changed_count,
            errors=errors,
        )

    def render(
        self,
        transactions: list[Transaction],
        *,
        key: str = "txn-table",
    ) -> EditResult | None:
        """Render the editable transaction grid and handle explicit batch saves.

        Args:
            transactions: Canonical transactions to display and allow editing on.
            key: Namespace prefix for all ``st.session_state`` entries created by
                this grid (``{key}_df``, ``{key}_original``, ``{key}_editor``,
                ``{key}_save``).

        Returns:
            ``None`` if there are no transactions or the user has not clicked
            ``Save changes``; otherwise an :class:`EditResult`.
        """
        if not transactions:
            st.info("No transactions to display.")
            return None

        df_key = f"{key}_df"
        orig_key = f"{key}_original"
        if df_key not in st.session_state:
            st.session_state[df_key] = self._build_dataframe(transactions)
            st.session_state[orig_key] = list(transactions)

        editable = set(self._config.editable_columns)
        baseline_df: pd.DataFrame = st.session_state[df_key]
        original_transactions: list[Transaction] = st.session_state.get(
            orig_key, list(transactions)
        )

        editor_height: int | Literal["auto"] = (
            self._config.max_height if self._config.show_scrollbar else "auto"
        )
        edited_df = st.data_editor(
            baseline_df,
            key=f"{key}_editor",
            column_config={
                "id": None,
                "date": st.column_config.DateColumn("Date", disabled=True, format="YYYY-MM-DD"),
                "amount": st.column_config.NumberColumn("Amount", disabled=True, format="₹%.2f"),
                "description": st.column_config.TextColumn(
                    "Description",
                    disabled="description" not in editable,
                    width="large",
                ),
                "category": st.column_config.SelectboxColumn(
                    "Category",
                    options=[c.value for c in TransactionCategory],
                    required=True,
                    disabled="category" not in editable,
                ),
                "merchant": st.column_config.TextColumn(
                    "Merchant",
                    disabled="merchant" not in editable,
                ),
                "notes": st.column_config.TextColumn(
                    "Notes",
                    disabled="notes" not in editable,
                ),
            },
            hide_index=True,
            num_rows="fixed",
            height=editor_height,
        )

        col1, _col2 = st.columns([1, 4])
        with col1:
            save_clicked = st.button("Save changes", type="primary", key=f"{key}_save")

        if not save_clicked:
            return None

        result = self._diff_and_validate(baseline_df, edited_df, original_transactions)
        if result.is_success:
            st.session_state[df_key] = edited_df.copy()
            st.session_state[orig_key] = result.updated_transactions
        else:
            for err in result.errors:
                st.error(err)

        return result
