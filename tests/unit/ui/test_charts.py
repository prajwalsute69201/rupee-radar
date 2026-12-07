"""Unit tests for the interactive Plotly charts component."""

from __future__ import annotations

from contextlib import nullcontext
from decimal import Decimal
from unittest.mock import patch

import plotly.graph_objects as go

from src.analytics.rankings import CategoryRanking, MerchantRanking
from src.cleaners.currency import format_inr
from src.models.metrics import MonthlyMetrics
from src.models.transaction import TransactionCategory
from src.ui.components import ChartConfig, ChartsComponent, ChartType


def _make_monthly(year: int, month: int, income: Decimal, expenses: Decimal) -> MonthlyMetrics:
    return MonthlyMetrics(
        year=year,
        month=month,
        total_income=income,
        total_expenses=expenses,
        net_cashflow=income - expenses,
        by_category=[],
        transaction_count=10,
    )


def _make_category(
    category: TransactionCategory,
    amount: Decimal,
    rank: int = 1,
) -> CategoryRanking:
    return CategoryRanking(
        category=category,
        total_amount=amount,
        transaction_count=5,
        percentage_of_total=10.0,
        rank=rank,
        merchant_count=2,
    )


def _make_merchant(
    name: str,
    amount: Decimal,
    rank: int = 1,
    txn_count: int = 4,
) -> MerchantRanking:
    return MerchantRanking(
        merchant=name,
        category=TransactionCategory.DINING,
        total_amount=amount,
        transaction_count=txn_count,
        percentage_of_total=15.0,
        rank=rank,
    )


class TestChartsComponent:
    """Guards, truncation, Indian hover formatting, and layout tests."""

    def setup_method(self) -> None:
        self.charts = ChartsComponent()

    def test_chart_type_enum_members(self) -> None:
        assert ChartType.SPENDING_TREND.value == "spending_trend"
        assert ChartType.CATEGORY_BREAKDOWN.value == "category_breakdown"
        assert ChartType.TOP_MERCHANTS.value == "top_merchants"

    def test_spending_trend_single_month_guard(self) -> None:
        single = [_make_monthly(2024, 1, Decimal("80000"), Decimal("45000"))]
        with (
            patch("src.ui.components.charts.st.info") as mock_info,
            patch("src.ui.components.charts.st.plotly_chart") as mock_chart,
        ):
            self.charts.render_spending_trend(single)

        mock_info.assert_called_once()
        mock_chart.assert_not_called()

    def test_spending_trend_three_months_renders_two_traces(self) -> None:
        monthly = [
            _make_monthly(2024, 1, Decimal("80000"), Decimal("45000")),
            _make_monthly(2024, 2, Decimal("85000"), Decimal("50000")),
            _make_monthly(2024, 3, Decimal("90000"), Decimal("42000")),
        ]
        with patch("src.ui.components.charts.st.plotly_chart") as mock_chart:
            self.charts.render_spending_trend(monthly)

        mock_chart.assert_called_once()
        fig = mock_chart.call_args.args[0]
        assert isinstance(fig, go.Figure)
        assert len(fig.data) == 2
        assert fig.data[0].name == "Expenses"
        assert fig.data[1].name == "Income"
        assert list(fig.data[0].x) == ["Jan 2024", "Feb 2024", "Mar 2024"]
        assert "₹" in fig.data[0].hovertemplate
        assert mock_chart.call_args.kwargs["width"] == "stretch"
        assert mock_chart.call_args.kwargs["theme"] == "streamlit"
        assert mock_chart.call_args.kwargs["key"] == "chart-spending-trend"

    def test_category_breakdown_empty_guard(self) -> None:
        with (
            patch("src.ui.components.charts.st.info") as mock_info,
            patch("src.ui.components.charts.st.plotly_chart") as mock_chart,
        ):
            self.charts.render_category_breakdown([])

        mock_info.assert_called_once()
        mock_chart.assert_not_called()

    def test_category_breakdown_zero_total_guard(self) -> None:
        zeros = [_make_category(TransactionCategory.DINING, Decimal("0"))]
        with (
            patch("src.ui.components.charts.st.info") as mock_info,
            patch("src.ui.components.charts.st.plotly_chart") as mock_chart,
        ):
            self.charts.render_category_breakdown(zeros)

        mock_info.assert_called_once()
        mock_chart.assert_not_called()

    def test_category_breakdown_truncation_groups_tail_into_other(self) -> None:
        all_cats = list(TransactionCategory)[:12]
        rankings = [
            _make_category(cat, Decimal(str(12000 - idx * 500)), rank=idx + 1)
            for idx, cat in enumerate(all_cats)
        ]
        charts = ChartsComponent(ChartConfig(max_merchants=8))

        with patch("src.ui.components.charts.st.plotly_chart") as mock_chart:
            charts.render_category_breakdown(rankings)

        fig = mock_chart.call_args.args[0]
        pie = fig.data[0]
        assert len(pie.labels) == 9
        assert pie.labels[-1] == "Other"

    def test_category_breakdown_valid_three_slices(self) -> None:
        rankings = [
            _make_category(TransactionCategory.DINING, Decimal("12000"), rank=1),
            _make_category(TransactionCategory.GROCERIES, Decimal("8000"), rank=2),
            _make_category(TransactionCategory.TRANSPORT, Decimal("4000"), rank=3),
        ]
        with patch("src.ui.components.charts.st.plotly_chart") as mock_chart:
            self.charts.render_category_breakdown(rankings)

        fig = mock_chart.call_args.args[0]
        pie = fig.data[0]
        assert len(pie.labels) == 3
        assert "₹" in pie.hovertemplate
        assert "%" in pie.hovertemplate
        assert mock_chart.call_args.kwargs["key"] == "chart-category-breakdown"

    def test_top_merchants_empty_guard(self) -> None:
        with (
            patch("src.ui.components.charts.st.info") as mock_info,
            patch("src.ui.components.charts.st.plotly_chart") as mock_chart,
        ):
            self.charts.render_top_merchants([])

        mock_info.assert_called_once()
        mock_chart.assert_not_called()

    def test_top_merchants_truncation_and_long_name_shortening(self) -> None:
        merchants = [
            _make_merchant(
                "Very Long Merchant Name Exceeding Thirty Characters Ltd"
                if idx == 0
                else f"Merchant {idx}",
                Decimal(str(20000 - idx * 1000)),
                rank=idx + 1,
            )
            for idx in range(12)
        ]
        charts = ChartsComponent(ChartConfig(max_merchants=8))

        with patch("src.ui.components.charts.st.plotly_chart") as mock_chart:
            charts.render_top_merchants(merchants)

        fig = mock_chart.call_args.args[0]
        bar = fig.data[0]
        assert len(bar.y) == 8
        assert len(bar.y[0]) <= 30
        assert bar.y[0].endswith("…")
        assert fig.layout.yaxis.autorange == "reversed"

    def test_top_merchants_valid_three_bars(self) -> None:
        merchants = [
            _make_merchant("Swiggy", Decimal("15000"), rank=1, txn_count=12),
            _make_merchant("Amazon", Decimal("9500"), rank=2, txn_count=4),
            _make_merchant("Uber", Decimal("3200"), rank=3, txn_count=8),
        ]
        with patch("src.ui.components.charts.st.plotly_chart") as mock_chart:
            self.charts.render_top_merchants(merchants)

        fig = mock_chart.call_args.args[0]
        bar = fig.data[0]
        assert len(bar.y) == 3
        assert "₹" in bar.hovertemplate
        assert "transactions" in bar.hovertemplate
        assert mock_chart.call_args.kwargs["key"] == "chart-top-merchants"

    def test_format_inr_called_for_all_hover_amounts(self) -> None:
        monthly = [
            _make_monthly(2024, 1, Decimal("80000"), Decimal("45000")),
            _make_monthly(2024, 2, Decimal("85000"), Decimal("50000")),
        ]
        categories = [
            _make_category(TransactionCategory.DINING, Decimal("12000"), rank=1),
            _make_category(TransactionCategory.GROCERIES, Decimal("8000"), rank=2),
        ]
        merchants = [
            _make_merchant("Swiggy", Decimal("12000"), rank=1),
            _make_merchant("BigBasket", Decimal("8000"), rank=2),
        ]

        with (
            patch(
                "src.ui.components.charts.format_inr",
                wraps=format_inr,
            ) as mock_fmt,
            patch("src.ui.components.charts.st.plotly_chart"),
        ):
            self.charts.render_spending_trend(monthly)  # 2 months * 2 series = 4
            self.charts.render_category_breakdown(categories)  # 2 categories = 2
            self.charts.render_top_merchants(merchants)  # 2 merchants = 2

        assert mock_fmt.call_count == 8

    def test_render_all_layout_and_three_charts(self) -> None:
        monthly = [
            _make_monthly(2024, 1, Decimal("80000"), Decimal("45000")),
            _make_monthly(2024, 2, Decimal("85000"), Decimal("50000")),
        ]
        categories = [_make_category(TransactionCategory.DINING, Decimal("12000"), rank=1)]
        merchants = [_make_merchant("Swiggy", Decimal("12000"), rank=1)]

        with (
            patch(
                "src.ui.components.charts.st.columns",
                return_value=[nullcontext(), nullcontext()],
            ) as mock_columns,
            patch("src.ui.components.charts.st.plotly_chart") as mock_chart,
        ):
            self.charts.render_all(monthly, categories, merchants)

        mock_columns.assert_called_once_with([2, 1])
        assert mock_chart.call_count == 3
        keys = [call.kwargs["key"] for call in mock_chart.call_args_list]
        assert keys == [
            "chart-spending-trend",
            "chart-category-breakdown",
            "chart-top-merchants",
        ]
