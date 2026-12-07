"""Unit tests for the Streamlit KPI summary cards component."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from src.analytics.rankings import (
    CategoryRanking,
    DistributionStats,
    MerchantRanking,
)
from src.insights.fact_extractor import FactManifest
from src.models.metrics import MonthlyMetrics
from src.models.transaction import TransactionCategory
from src.ui.components import KPICard, KPICards, KPIConfig
from src.ui.components.metrics_cards import _abbreviate_inr


def _make_manifest(
    *,
    months_covered: int = 1,
    total_income: Decimal = Decimal("85000"),
    total_expenses: Decimal = Decimal("50000"),
    avg_monthly_expenses: Decimal | None = None,
    recurring_annualized_total: Decimal = Decimal("120000"),
    recurring_share_of_expenses: float = 20.0,
) -> FactManifest:
    """Build a valid FactManifest fixture for pure unit testing."""
    avg_exp = (
        avg_monthly_expenses
        if avg_monthly_expenses is not None
        else (total_expenses / Decimal(months_covered))
    )
    avg_inc = total_income / Decimal(months_covered)
    return FactManifest(
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
        months_covered=months_covered,
        total_income=total_income,
        total_expenses=total_expenses,
        net_cashflow=total_income - total_expenses,
        avg_monthly_expenses=avg_exp,
        avg_monthly_income=avg_inc,
        top_categories=[
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=total_expenses,
                transaction_count=10,
                percentage_of_total=100.0,
                rank=1,
                merchant_count=2,
            )
        ],
        category_percentages_sum_to_100=True,
        top_merchants=[
            MerchantRanking(
                merchant="Swiggy",
                category=TransactionCategory.DINING,
                total_amount=total_expenses,
                transaction_count=10,
                percentage_of_total=100.0,
                rank=1,
            )
        ],
        unknown_merchant_percentage=0.0,
        mom_movers=[],
        distribution=DistributionStats(
            count=10,
            mean=Decimal("5000"),
            median=Decimal("4500"),
            std=Decimal("2500"),
            p50=Decimal("4500"),
            p90=Decimal("9000"),
            p95=Decimal("10500"),
            p99=Decimal("12000"),
            min=Decimal("500"),
            max=Decimal("12000"),
            total=total_expenses,
        ),
        merchant_hhi=2500.0,
        hhi_interpretation="moderate",
        recurring_count=2,
        recurring_annualized_total=recurring_annualized_total,
        recurring_share_of_expenses=recurring_share_of_expenses,
        has_unknown_merchants=False,
        has_partial_months=False,
        excluded_categories=[],
    )


def _make_monthly_metrics(
    *,
    total_income: Decimal = Decimal("80000"),
    total_expenses: Decimal = Decimal("40000"),
) -> MonthlyMetrics:
    """Build a valid MonthlyMetrics fixture for trend delta testing."""
    return MonthlyMetrics(
        year=2023,
        month=12,
        total_income=total_income,
        total_expenses=total_expenses,
        net_cashflow=total_income - total_expenses,
        by_category=[],
        transaction_count=20,
    )


class TestAbbreviateInr:
    """Pure formatting and Indian abbreviation unit tests."""

    @pytest.mark.parametrize(
        ("amount", "expected"),
        [
            (Decimal("5000"), "₹5,000"),
            (Decimal("123456"), "₹1.23L"),
            (Decimal("1234567"), "₹12.35L"),
            (Decimal("200000"), "₹2L"),
            (Decimal("120000"), "₹1.2L"),
            (Decimal("10000000"), "₹1Cr"),
            (Decimal("25000000"), "₹2.5Cr"),
            (Decimal("-5000"), "\u2212₹5,000"),
            (Decimal("-123456"), "\u2212₹1.23L"),
            (Decimal("0"), "₹0"),
        ],
    )
    def test_abbreviate_inr_cases(self, amount: Decimal, expected: str) -> None:
        assert _abbreviate_inr(amount) == expected


class TestKPICards:
    """Card construction, trend deltas, severity rules, and render tests."""

    def test_build_cards_full_manifest_four_cards(self) -> None:
        manifest = _make_manifest()
        cards = KPICards().build_cards(manifest)

        assert len(cards) == 4
        assert cards[0].label == "Total expenses"
        assert "₹" in cards[0].value
        assert cards[0].severity == "neutral"
        assert cards[0].delta is None
        assert cards[0].delta_color == "off"

        assert cards[1].label == "Total income"
        assert cards[1].severity == "positive"

        assert cards[2].label == "Net cashflow"
        assert cards[2].severity == "positive"

        assert cards[3].label == "Recurring / year"
        assert cards[3].severity == "neutral"
        assert cards[3].help_text == "20.0% of annualized expenses"

    def test_negative_net_cashflow_is_critical_with_unicode_minus(self) -> None:
        manifest = _make_manifest(total_income=Decimal("40000"), total_expenses=Decimal("45000"))
        cards = KPICards().build_cards(manifest)

        cashflow_card = cards[2]
        assert cashflow_card.label == "Net cashflow"
        assert cashflow_card.severity == "critical"
        assert cashflow_card.value == "\u2212₹5,000"
        assert cashflow_card.value.startswith("\u2212")

    def test_trend_delta_with_previous_month(self) -> None:
        manifest = _make_manifest(total_expenses=Decimal("50000"))
        previous = _make_monthly_metrics(total_expenses=Decimal("40000"))

        cards = KPICards().build_cards(manifest, previous=previous)

        assert cards[0].delta == "+₹10,000"
        assert cards[0].delta_color == "inverse"
        assert cards[1].delta == "+₹5,000"
        assert cards[1].delta_color == "normal"

    def test_negative_expense_delta_uses_ascii_minus_for_streamlit(self) -> None:
        manifest = _make_manifest(total_expenses=Decimal("35000"))
        previous = _make_monthly_metrics(total_expenses=Decimal("45000"))

        cards = KPICards().build_cards(manifest, previous=previous)
        assert cards[0].delta == "-₹10,000"
        assert cards[0].delta_color == "inverse"

    def test_recurring_warning_threshold(self) -> None:
        warn_manifest = _make_manifest(recurring_share_of_expenses=45.0)
        ok_manifest = _make_manifest(recurring_share_of_expenses=20.0)

        warn_cards = KPICards().build_cards(warn_manifest)
        ok_cards = KPICards().build_cards(ok_manifest)

        assert warn_cards[3].severity == "warning"
        assert ok_cards[3].severity == "neutral"

    def test_show_recurring_card_false_returns_three_cards(self) -> None:
        config = KPIConfig(show_recurring_card=False)
        cards = KPICards(config=config).build_cards(_make_manifest())
        assert len(cards) == 3
        assert [c.label for c in cards] == ["Total expenses", "Total income", "Net cashflow"]

    def test_kpi_card_validates_delta_color_and_severity(self) -> None:
        with pytest.raises(ValidationError):
            KPICard(
                label="Test",
                value="₹100",
                delta=None,
                delta_color="#ff0000",  # type: ignore[arg-type]
                severity="neutral",
            )

    def test_render_smoke_and_selector_keys(self) -> None:
        manifest = _make_manifest()
        kpi = KPICards()
        cards = kpi.build_cards(manifest)
        fake_cols = [nullcontext() for _ in cards]

        with (
            patch(
                "src.ui.components.metrics_cards.st.columns", return_value=fake_cols
            ) as mock_columns,
            patch(
                "src.ui.components.metrics_cards.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ) as mock_container,
            patch("src.ui.components.metrics_cards.st.metric") as mock_metric,
        ):
            kpi.render(cards)

        mock_columns.assert_called_once_with(4, gap="medium")
        container_keys = [call.kwargs["key"] for call in mock_container.call_args_list]
        assert container_keys == [
            "kpi-total-expenses-neutral",
            "kpi-total-income-positive",
            "kpi-net-cashflow-positive",
            "kpi-recurring-year-neutral",
        ]
        assert mock_metric.call_count == 4
        first_call = mock_metric.call_args_list[0].kwargs
        assert first_call["label"] == "Total expenses"
        assert first_call["value"] == "₹50,000"
        assert first_call["delta"] is None
        assert first_call["delta_color"] == "off"

    def test_render_from_manifest_delegates_cleanly(self) -> None:
        manifest = _make_manifest()
        kpi = KPICards()
        mock_col = MagicMock()
        mock_col.__enter__ = MagicMock(return_value=None)
        mock_col.__exit__ = MagicMock(return_value=False)

        with (
            patch("src.ui.components.metrics_cards.st.columns", return_value=[mock_col] * 4),
            patch(
                "src.ui.components.metrics_cards.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.metrics_cards.st.metric") as mock_metric,
        ):
            kpi.render_from_manifest(manifest)

        assert mock_metric.call_count == 4
