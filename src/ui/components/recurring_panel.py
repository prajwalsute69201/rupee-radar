"""Recurring commitments hub component for Streamlit.

Renders detected recurring payments and annualized projections (Tasks 4.1-4.4)
as a scannable, category-grouped panel displaying Indian-formatted annual and
monthly costs, variable-bill prediction ranges, next expected billing dates,
confidence indicators, and per-item dismissal controls for false positives.

Design Principles
-----------------
- **Read-only consumer:** Consumes :class:`~src.analytics.projections.AnnualProjection`
  and optional :class:`~src.models.recurring.RecurringTransaction` objects without
  modifying upstream analytics modules.
- **Stateless action return contract:** :meth:`RecurringPanel.render` does not
  persist dismissals in ``st.session_state``; it returns only the items the user
  acted on in the current rerun (``dict[str, RecurringAction]``). The caller is
  responsible for merging actions into session state, filtering dismissed items
  before rendering, and excluding dismissed merchants from future analytics runs.
- **Per-item dismissal only:** Group-level dismissal is intentionally omitted
  (future enhancement) so users can dismiss a single false positive without
  dropping legitimate commitments in the same category.
- **Indian currency formatting:** All rupee amounts route through
  :func:`~src.cleaners.currency.format_inr` (Task 2.1). Annual amounts use full
  Indian grouping rather than KPI-card abbreviations for clarity.

Integration Contract (``src/ui/app.py``)
----------------------------------------
Downstream wiring filters dismissed items from session state and merges newly
returned actions::

    if "recurring_projections" in st.session_state:
        panel = RecurringPanel()
        dismissed = st.session_state.get("dismissed_recurring", set())
        visible = [
            p for p in st.session_state["recurring_projections"] if p.merchant not in dismissed
        ]
        actions = panel.render(
            visible,
            recurring_transactions=st.session_state.get("recurring_transactions"),
        )
        for merchant, action in actions.items():
            if action == RecurringAction.DISMISS:
                dismissed.add(merchant)
        st.session_state["dismissed_recurring"] = dismissed
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from enum import StrEnum

import streamlit as st
from pydantic import BaseModel, ConfigDict, Field

from src.analytics.projections import AnnualProjection
from src.analytics.variance_classifier import VarianceType
from src.cleaners.currency import format_inr
from src.models.recurring import RecurringTransaction
from src.models.transaction import TransactionCategory

_MAX_MERCHANT_NAME_LEN = 30
_EN_DASH = "\u2013"


class RecurringAction(StrEnum):
    """User review actions for an individual recurring commitment."""

    DISMISS = "dismiss"
    KEEP = "keep"
    CONFIRM = "confirm"


class RecurringPanelConfig(BaseModel):
    """Configuration options controlling recurring commitments panel display.

    Attributes:
        group_by_category: Group commitments under category headers when ``True``;
            otherwise aggregate into a single ``OTHER`` group.
        show_variable_ranges: Display min/max annualized bounds (en-dash separated)
            for ``VARIABLE`` commitments rather than only the annualized mean.
        show_confidence: Render a confidence progress bar per commitment.
        show_dismiss_button: Render per-item dismiss button to flag false positives.
        min_confidence_for_display: Minimum detection confidence (``0.0`` to ``1.0``)
            required unless an item is explicitly confirmed.
        max_items_per_group: Maximum commitments rendered per category expander.
    """

    model_config = ConfigDict(frozen=True)

    group_by_category: bool = True
    show_variable_ranges: bool = True
    show_confidence: bool = True
    show_dismiss_button: bool = True
    min_confidence_for_display: float = Field(default=0.5, ge=0.0, le=1.0)
    max_items_per_group: int = 20


class RecurringGroup(BaseModel):
    """Category-grouped collection of annualized recurring commitments."""

    model_config = ConfigDict(frozen=True)

    category: TransactionCategory
    items: list[AnnualProjection]
    group_annualized_total: Decimal
    group_monthly_total: Decimal


def _format_range(annualized_min: Decimal, annualized_max: Decimal) -> str:
    """Format a variable recurring range using an en dash (U+2013) and ``/yr`` suffix."""
    min_str = format_inr(annualized_min, include_symbol=True, paisa=False)
    if annualized_min == annualized_max:
        return f"{min_str}/yr"
    max_str = format_inr(annualized_max, include_symbol=True, paisa=False)
    return f"{min_str}{_EN_DASH}{max_str}/yr"


def _truncate_merchant_name(name: str, max_len: int = _MAX_MERCHANT_NAME_LEN) -> str:
    """Truncate long merchant names with an ellipsis for narrow expander columns."""
    if len(name) <= max_len:
        return name
    return f"{name[: max_len - 1].rstrip()}…"


def _build_next_date_lookup(
    recurring_transactions: list[RecurringTransaction] | None,
) -> tuple[dict[tuple[str, TransactionCategory], date], dict[str, date]]:
    """Index next expected dates by ``(merchant, category)`` and fallback ``merchant``."""
    by_pair: dict[tuple[str, TransactionCategory], date] = {}
    by_merchant: dict[str, date] = {}
    if not recurring_transactions:
        return by_pair, by_merchant

    for rt in recurring_transactions:
        if rt.next_expected_date is not None:
            by_pair[(rt.merchant, rt.category)] = rt.next_expected_date
            by_merchant.setdefault(rt.merchant, rt.next_expected_date)
    return by_pair, by_merchant


class RecurringPanel:
    """Pure group builder and Streamlit renderer for recurring commitments."""

    def __init__(self, config: RecurringPanelConfig | None = None) -> None:
        """Initialize the recurring panel with optional :class:`RecurringPanelConfig`."""
        self._config = config if config is not None else RecurringPanelConfig()

    @property
    def config(self) -> RecurringPanelConfig:
        """Return the active :class:`RecurringPanelConfig`."""
        return self._config

    def build_groups(
        self,
        projections: list[AnnualProjection],
        *,
        confirmed: set[str] | None = None,
    ) -> list[RecurringGroup]:
        """Filter, group, and sort recurring projections without touching Streamlit.

        Args:
            projections: Detected recurring projections from Task 4.4.
            confirmed: Optional set of merchant names pinned via
                :attr:`RecurringAction.CONFIRM` (bypassing confidence filtering).

        Returns:
            List of :class:`RecurringGroup` objects sorted by
            ``group_annualized_total`` descending.
        """
        pinned = confirmed or set()
        filtered = [
            p
            for p in projections
            if p.confidence >= self._config.min_confidence_for_display or p.merchant in pinned
        ]
        if not filtered:
            return []

        buckets: dict[TransactionCategory, list[AnnualProjection]] = defaultdict(list)
        for proj in filtered:
            group_cat = (
                proj.category if self._config.group_by_category else TransactionCategory.OTHER
            )
            buckets[group_cat].append(proj)

        groups: list[RecurringGroup] = []
        for category, items in buckets.items():
            sorted_items = sorted(items, key=lambda p: p.annualized_amount, reverse=True)
            capped_items = sorted_items[: self._config.max_items_per_group]
            group_annualized = sum((p.annualized_amount for p in capped_items), Decimal("0"))
            group_monthly = sum((p.monthly_equivalent for p in capped_items), Decimal("0"))
            groups.append(
                RecurringGroup(
                    category=category,
                    items=capped_items,
                    group_annualized_total=group_annualized,
                    group_monthly_total=group_monthly,
                )
            )

        groups.sort(key=lambda g: g.group_annualized_total, reverse=True)
        return groups

    def render(
        self,
        projections: list[AnnualProjection],
        *,
        recurring_transactions: list[RecurringTransaction] | None = None,
        confirmed: set[str] | None = None,
        key: str = "recurring-panel",
    ) -> dict[str, RecurringAction]:
        """Render grouped recurring commitments and return per-item user actions.

        Args:
            projections: Visible annualized recurring projections (already
                filtered for prior dismissals by the caller).
            recurring_transactions: Optional recurring series from Task 4.1-4.3
                used to look up ``next_expected_date`` per ``(merchant, category)``.
            confirmed: Optional set of confirmed merchant names exempt from
                confidence-threshold hiding.
            key: Base widget key prefix for namespacing buttons and containers.

        Returns:
            Mapping of ``{merchant: RecurringAction}`` only for items acted on
            during this rerun.
        """
        groups = self.build_groups(projections, confirmed=confirmed)
        if not groups:
            st.info("No recurring commitments detected yet.")
            return {}

        total_annualized = sum((g.group_annualized_total for g in groups), Decimal("0"))
        with st.container(key=f"{key}-summary"):
            st.metric(
                "Total recurring commitments (annual)",
                format_inr(total_annualized, include_symbol=True, paisa=False),
            )

        by_pair, by_merchant = _build_next_date_lookup(recurring_transactions)
        actions: dict[str, RecurringAction] = {}

        for idx, group in enumerate(groups):
            category_title = group.category.value.replace("_", " ").title()
            group_total_str = format_inr(
                group.group_annualized_total, include_symbol=True, paisa=False
            )
            # Heuristic: expand the highest-cost category by default to keep long panels scannable.
            with st.expander(f"{category_title} — {group_total_str}/year", expanded=(idx == 0)):
                for item in group.items:
                    col1, col2, col3, col4 = st.columns([3, 2, 2, 1])
                    with col1:
                        display_name = _truncate_merchant_name(item.merchant)
                        st.markdown(f"**{display_name}**")
                        st.caption(
                            f"{item.frequency.value.lower()} · {item.variance_type.value.lower()}"
                        )
                        if item.variance_type == VarianceType.IRREGULAR:
                            st.warning("Irregular — amount varies significantly")

                    with col2:
                        if (
                            self._config.show_variable_ranges
                            and item.variance_type == VarianceType.VARIABLE
                            and item.annualized_min is not None
                            and item.annualized_max is not None
                        ):
                            st.markdown(_format_range(item.annualized_min, item.annualized_max))
                        else:
                            annual_str = format_inr(
                                item.annualized_amount, include_symbol=True, paisa=False
                            )
                            st.markdown(f"{annual_str}/yr")

                        next_date = by_pair.get(
                            (item.merchant, item.category),
                            by_merchant.get(item.merchant),
                        )
                        if next_date is not None:
                            st.caption(f"Next: {next_date.strftime('%d %b %Y')}")

                    with col3:
                        monthly_str = format_inr(
                            item.monthly_equivalent, include_symbol=True, paisa=False
                        )
                        st.caption(f"≈ {monthly_str}/mo")
                        if self._config.show_confidence:
                            st.progress(
                                float(item.confidence),
                                text=f"{item.confidence:.0%} confidence",
                            )

                    with col4:
                        if self._config.show_dismiss_button:
                            tooltip = (
                                f"Not recurring: {item.merchant}"
                                if len(item.merchant) > _MAX_MERCHANT_NAME_LEN
                                else "Not recurring"
                            )
                            if st.button(
                                "✕",
                                key=f"{key}-dismiss-{item.category.value}-{item.merchant}",
                                help=tooltip,
                            ):
                                actions[item.merchant] = RecurringAction.DISMISS

        return actions
