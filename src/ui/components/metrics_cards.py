"""Responsive KPI summary cards component for Streamlit.

Renders Indian-formatted financial KPI cards (total expenses, total income,
net cashflow, and optional annualized recurring commitments) directly from a
pre-computed :class:`~src.insights.fact_extractor.FactManifest` and optional
prior-period :class:`~src.models.metrics.MonthlyMetrics`.

Design Principles
-----------------
- **Zero business-logic computation:** Consumes audited totals and ratios from
  Tasks 5.3 and 6.1 rather than aggregating transactions inside the UI layer.
- **Indian numbering system:** All currency values route through
  :func:`~src.cleaners.currency.format_inr` (Task 2.1) for values below the
  abbreviation threshold and compact lakh (``L``) / crore (``Cr``) notation
  above it so numbers remain readable in narrow 4-column card layouts.
- **Testable separation:** :meth:`KPICards.build_cards` is pure and returns
  frozen :class:`KPICard` models without touching Streamlit; :meth:`KPICards.render`
  maps those cards to ``st.columns``, ``st.container(key=...)``, and ``st.metric``.

Integration Contract (``src/ui/app.py``)
----------------------------------------
Downstream wiring (Task 8.4+) invokes :meth:`KPICards.render_from_manifest`
once the pipeline produces a ``FactManifest``::

    if "manifest" in st.session_state:
        manifest = st.session_state["manifest"]
        previous = st.session_state.get("previous_month_metrics")
        kpi = KPICards()
        kpi.render_from_manifest(manifest, previous)
    else:
        st.info("Upload a statement to see your KPIs.")
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import streamlit as st
from pydantic import BaseModel, ConfigDict

from src.cleaners.currency import format_inr
from src.insights.fact_extractor import FactManifest
from src.models.metrics import MonthlyMetrics

DeltaColor = Literal["normal", "inverse", "off"]
CardSeverity = Literal["neutral", "positive", "warning", "critical"]

_LAKH = Decimal("100000")
_CRORE = Decimal("10000000")
_UNICODE_MINUS = "\u2212"


class KPIConfig(BaseModel):
    """Configuration options controlling KPI card formatting and thresholds.

    Attributes:
        abbreviate_threshold: Values at or above this threshold (default ``₹1,00,000``)
            are abbreviated as lakhs (``L``) or crores (``Cr``) for card readability.
        show_trends: Whether to show month-over-month deltas when prior-month
            :class:`MonthlyMetrics` are supplied.
        show_recurring_card: Whether to include the 4th recurring commitments card.
        recurring_warning_threshold: Percentage threshold (aligned with Task 6.2)
            above which recurring expense share raises ``warning`` severity.
    """

    model_config = ConfigDict(frozen=True)

    abbreviate_threshold: Decimal = _LAKH
    show_trends: bool = True
    show_recurring_card: bool = True
    recurring_warning_threshold: float = 40.0


class KPICard(BaseModel):
    """Immutable view-model representing a single formatted KPI card."""

    model_config = ConfigDict(frozen=True)

    label: str
    value: str
    delta: str | None = None
    delta_color: DeltaColor = "off"
    severity: CardSeverity = "neutral"
    help_text: str | None = None


def _trim_decimal_str(scaled: Decimal) -> str:
    """Format a quantized Decimal without trailing fractional zeros (e.g. 2.00 -> 2)."""
    text = f"{scaled:.2f}".rstrip("0").rstrip(".")
    return text


def _abbreviate_inr(value: Decimal, threshold: Decimal = _LAKH) -> str:
    """Format a Decimal as Indian currency, abbreviating values >= threshold as L/Cr.

    Routes values below ``threshold`` through :func:`format_inr`, prefixes
    negative values with Unicode minus (U+2212) for visual alignment at
    display sizes, and trims trailing zeros on ``L`` / ``Cr`` abbreviations for
    compact card density.
    """
    is_negative = value < Decimal("0")
    abs_val = abs(value)
    sign_prefix = _UNICODE_MINUS if is_negative else ""

    if abs_val < threshold:
        return f"{sign_prefix}{format_inr(abs_val, include_symbol=True, paisa=False)}"

    if abs_val < _CRORE:
        scaled = (abs_val / _LAKH).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        unit = "L"
    else:
        scaled = (abs_val / _CRORE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        unit = "Cr"

    return f"{sign_prefix}₹{_trim_decimal_str(scaled)}{unit}"


def _format_delta_inr(delta_amount: Decimal) -> str:
    """Format a signed rupee delta for ``st.metric(delta=...)``.

    Uses ASCII ``-`` for negative deltas so Streamlit's ``st.metric`` detects
    the downward direction accurately while preserving Indian comma grouping via
    :func:`format_inr`.
    """
    prefix = "+" if delta_amount >= Decimal("0") else "-"
    return f"{prefix}{format_inr(abs(delta_amount), include_symbol=True, paisa=False)}"


def _slugify(label: str) -> str:
    """Convert a card label into a CSS-safe kebab-case slug."""
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


class KPICards:
    """Pure view-model builder and Streamlit renderer for KPI summary cards."""

    def __init__(self, config: KPIConfig | None = None) -> None:
        """Initialize the KPI card builder with optional :class:`KPIConfig`."""
        self._config = config if config is not None else KPIConfig()

    @property
    def config(self) -> KPIConfig:
        """Return the active :class:`KPIConfig`."""
        return self._config

    def build_cards(
        self,
        manifest: FactManifest,
        previous: MonthlyMetrics | None = None,
    ) -> list[KPICard]:
        """Construct immutable :class:`KPICard` models from a ``FactManifest``.

        Pure and side-effect-free so card formatting, thresholds, and trend
        deltas can be unit-tested without a Streamlit runtime.
        """
        threshold = self._config.abbreviate_threshold
        show_delta = previous is not None and self._config.show_trends

        # Card 1: Total Expenses
        expense_delta: str | None = None
        expense_delta_color: DeltaColor = "off"
        if show_delta and previous is not None:
            expense_delta = _format_delta_inr(manifest.total_expenses - previous.total_expenses)
            expense_delta_color = "inverse"

        # Flag a single-month spike (>20% above average) without misclassifying
        # multi-month totals that naturally exceed a single monthly average.
        expense_severity: CardSeverity = (
            "warning"
            if (
                manifest.months_covered == 1
                and manifest.avg_monthly_expenses > Decimal("0")
                and manifest.total_expenses > manifest.avg_monthly_expenses * Decimal("1.2")
            )
            else "neutral"
        )

        cards: list[KPICard] = [
            KPICard(
                label="Total expenses",
                value=_abbreviate_inr(manifest.total_expenses, threshold),
                delta=expense_delta,
                delta_color=expense_delta_color,
                severity=expense_severity,
            ),
        ]

        # Card 2: Total Income
        income_delta: str | None = None
        income_delta_color: DeltaColor = "off"
        if show_delta and previous is not None:
            income_delta = _format_delta_inr(manifest.total_income - previous.total_income)
            income_delta_color = "normal"

        cards.append(
            KPICard(
                label="Total income",
                value=_abbreviate_inr(manifest.total_income, threshold),
                delta=income_delta,
                delta_color=income_delta_color,
                severity="positive" if manifest.total_income > Decimal("0") else "neutral",
            )
        )

        # Card 3: Net Cashflow
        cashflow_delta: str | None = None
        cashflow_delta_color: DeltaColor = "off"
        if show_delta and previous is not None:
            cashflow_delta = _format_delta_inr(manifest.net_cashflow - previous.net_cashflow)
            cashflow_delta_color = "normal"

        cards.append(
            KPICard(
                label="Net cashflow",
                value=_abbreviate_inr(manifest.net_cashflow, threshold),
                delta=cashflow_delta,
                delta_color=cashflow_delta_color,
                severity="positive" if manifest.net_cashflow >= Decimal("0") else "critical",
            )
        )

        # Card 4 (optional): Recurring Commitments
        if self._config.show_recurring_card:
            recurring_severity: CardSeverity = (
                "warning"
                if manifest.recurring_share_of_expenses >= self._config.recurring_warning_threshold
                else "neutral"
            )
            cards.append(
                KPICard(
                    label="Recurring / year",
                    value=_abbreviate_inr(manifest.recurring_annualized_total, threshold),
                    delta=None,
                    delta_color="off",
                    severity=recurring_severity,
                    help_text=f"{manifest.recurring_share_of_expenses:.1f}% of annualized expenses",
                )
            )

        return cards

    def render(self, cards: list[KPICard]) -> None:
        """Render pre-built :class:`KPICard` models in responsive Streamlit columns."""
        if not cards:
            return

        cols = st.columns(len(cards), gap="medium")
        for col, card in zip(cols, cards, strict=True):
            slug = _slugify(card.label)
            with col:
                with st.container(key=f"kpi-{slug}-{card.severity}"):
                    st.metric(
                        label=card.label,
                        value=card.value,
                        delta=card.delta,
                        delta_color=card.delta_color,
                        help=card.help_text,
                    )

    def render_from_manifest(
        self,
        manifest: FactManifest,
        previous: MonthlyMetrics | None = None,
    ) -> None:
        """Build KPI cards from ``manifest`` and render them immediately."""
        cards = self.build_cards(manifest, previous=previous)
        self.render(cards)
