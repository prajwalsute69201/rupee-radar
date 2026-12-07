"""Interactive Plotly charts component for RupeeRadar.

Builds and renders three core personal-finance visualizations directly from
pre-computed analytical models (Tasks 5.3, 5.4, and 6.1):

1. Monthly spending & income trend (``go.Scatter`` line chart)
2. Category breakdown (``go.Pie`` donut chart)
3. Top merchants by spending (``go.Bar`` horizontal bar chart)

Design Principles
-----------------
- **Plotly ``graph_objects`` only:** Uses ``go.Figure`` rather than Plotly Express
  for exact control over traces, dynamic horizontal-bar heights, legend
  placement, and pre-formatted Indian rupee hover templates.
- **Indian currency formatting in hover:** All currency values in hover
  tooltips are pre-formatted via :func:`~src.cleaners.currency.format_inr` and
  supplied as ``customdata`` strings (lists of lists) so hover labels show
  lakh/crore grouping rather than Western thousands commas.
- **Native Streamlit theming:** Charts pass ``width="stretch"`` and
  ``theme="streamlit"`` without hardcoding plot background colors.
- **Pure figure builders:** ``build_*_figure()`` methods construct ``go.Figure``
  objects without touching Streamlit, keeping chart logic unit-testable.

Integration Contract (``src/ui/app.py``)
----------------------------------------
Downstream wiring passes already-computed session outputs into
:meth:`ChartsComponent.render_all`::

    if "monthly_metrics" in st.session_state:
        charts = ChartsComponent()
        charts.render_all(
            monthly=st.session_state["monthly_metrics"],
            categories=st.session_state["category_rankings"],
            merchants=st.session_state["merchant_rankings"],
        )
    else:
        st.info("Upload a statement to see your charts.")

Note:
    Interactive click-selection (``on_select="rerun"``) is intentionally out of
    scope in this module and deferred to a future enhancement.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

import plotly.graph_objects as go
import streamlit as st
from pydantic import BaseModel, ConfigDict, Field

from src.analytics.rankings import CategoryRanking, MerchantRanking
from src.cleaners.currency import format_inr
from src.models.metrics import MonthlyMetrics

_MAX_MERCHANT_NAME_LEN = 30
_DEFAULT_COLOR_SEQUENCE: tuple[str, ...] = (
    "#1a1a2e",
    "#16213e",
    "#0f3460",
    "#533483",
    "#e94560",
    "#2d6a4f",
    "#b8860b",
    "#8b0000",
    "#4a4e69",
    "#9a8c98",
)


class ChartType(StrEnum):
    """Supported chart types exposed by :class:`ChartsComponent`."""

    SPENDING_TREND = "spending_trend"
    CATEGORY_BREAKDOWN = "category_breakdown"
    TOP_MERCHANTS = "top_merchants"


class ChartConfig(BaseModel):
    """Configuration options controlling Plotly chart layout and styling.

    Attributes:
        chart_height: Base chart height in pixels (fits 2-column desktop layouts).
        show_legend: Whether to display legends (can be set ``False`` on narrow
            mobile deployments to prevent donut/legend overlap).
        trend_markers: Whether to draw point markers on spending trend lines.
        donut_hole: Center hole ratio (``0.0`` to ``0.8``) for the category donut.
        max_merchants: Maximum slices/bars displayed before grouping/truncating.
        color_sequence: Muted palette aligned with ``.streamlit/config.toml``.
    """

    model_config = ConfigDict(frozen=True)

    chart_height: int = 350
    show_legend: bool = True
    trend_markers: bool = True
    donut_hole: float = Field(default=0.45, ge=0.0, le=0.8)
    max_merchants: int = 8
    color_sequence: list[str] = Field(default_factory=lambda: list(_DEFAULT_COLOR_SEQUENCE))


def _truncate_merchant_name(name: str, max_len: int = _MAX_MERCHANT_NAME_LEN) -> str:
    """Truncate overly long merchant names with an ellipsis to protect bar layouts."""
    if len(name) <= max_len:
        return name
    return f"{name[: max_len - 1].rstrip()}…"


def _format_month_label(metrics: MonthlyMetrics) -> str:
    """Format a MonthlyMetrics year/month pair as ``'Jan 2024'``."""
    return f"{date(metrics.year, metrics.month, 1):%b %Y}"


class ChartsComponent:
    """Pure Plotly figure builder and Streamlit renderer for dashboard charts."""

    def __init__(self, config: ChartConfig | None = None) -> None:
        """Initialize the charts component with optional :class:`ChartConfig`."""
        self._config = config if config is not None else ChartConfig()

    @property
    def config(self) -> ChartConfig:
        """Return the active :class:`ChartConfig`."""
        return self._config

    def build_spending_trend_figure(self, monthly: list[MonthlyMetrics]) -> go.Figure:
        """Construct the monthly expenses vs. income ``go.Figure`` line chart."""
        records = [
            {
                "year": m.year,
                "month": m.month,
                "label": _format_month_label(m),
                "expenses": float(m.total_expenses),
                "income": float(m.total_income),
                "expenses_fmt": format_inr(m.total_expenses, include_symbol=False, paisa=False),
                "income_fmt": format_inr(m.total_income, include_symbol=False, paisa=False),
            }
            for m in monthly
        ]
        labels = [str(r["label"]) for r in records]
        customdata = [[r["expenses_fmt"], r["income_fmt"]] for r in records]
        mode = "lines+markers" if self._config.trend_markers else "lines"
        colors = self._config.color_sequence
        expense_color = colors[0] if colors else "#1a1a2e"
        income_color = colors[5] if len(colors) > 5 else "#2d6a4f"

        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=labels,
                y=[r["expenses"] for r in records],
                name="Expenses",
                mode=mode,
                line={"color": expense_color, "width": 2.5},
                marker={"size": 7},
                customdata=customdata,
                hovertemplate=("<b>%{x}</b><br>Expenses: ₹%{customdata[0]}<extra></extra>"),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=labels,
                y=[r["income"] for r in records],
                name="Income",
                mode=mode,
                line={"color": income_color, "width": 2.5},
                marker={"size": 7},
                customdata=customdata,
                hovertemplate=("<b>%{x}</b><br>Income: ₹%{customdata[1]}<extra></extra>"),
            )
        )
        fig.update_layout(
            height=self._config.chart_height,
            margin={"l": 10, "r": 10, "t": 30, "b": 10},
            showlegend=self._config.show_legend,
            hovermode="x unified",
            legend={"orientation": "h", "yanchor": "bottom", "y": 1.02},
        )
        return fig

    def render_spending_trend(self, monthly: list[MonthlyMetrics]) -> None:
        """Render the monthly spending trend chart or an empty-state placeholder."""
        if len(monthly) < 2:
            st.info("At least two months of data are needed to show a trend.")
            return

        fig = self.build_spending_trend_figure(monthly)
        st.plotly_chart(fig, width="stretch", theme="streamlit", key="chart-spending-trend")

    def build_category_breakdown_figure(self, categories: list[CategoryRanking]) -> go.Figure:
        """Construct the category breakdown donut ``go.Figure`` (grouping excess tail)."""
        limit = self._config.max_merchants
        if len(categories) > limit:
            head = categories[:limit]
            tail = categories[limit:]
            other_total = sum((c.total_amount for c in tail), Decimal("0"))
            labels = [c.category.value.replace("_", " ").title() for c in head] + ["Other"]
            amounts = [c.total_amount for c in head] + [other_total]
        else:
            labels = [c.category.value.replace("_", " ").title() for c in categories]
            amounts = [c.total_amount for c in categories]

        values = [float(amount) for amount in amounts]
        customdata = [[format_inr(amount, include_symbol=False, paisa=False)] for amount in amounts]

        fig = go.Figure(
            go.Pie(
                labels=labels,
                values=values,
                hole=self._config.donut_hole,
                customdata=customdata,
                hovertemplate="<b>%{label}</b><br>₹%{customdata[0]} (%{percent:.1%})<extra></extra>",
                marker={"colors": self._config.color_sequence},
                textinfo="percent",
                sort=False,
            )
        )
        fig.update_layout(
            height=self._config.chart_height,
            margin={"l": 10, "r": 10, "t": 30, "b": 10},
            showlegend=self._config.show_legend,
            legend={"orientation": "v", "x": 1.0, "y": 0.5},
        )
        return fig

    def render_category_breakdown(self, categories: list[CategoryRanking]) -> None:
        """Render the category breakdown donut chart or an empty-state placeholder."""
        if not categories:
            st.info("No expense categories to display.")
            return

        if sum((c.total_amount for c in categories), Decimal("0")) <= Decimal("0"):
            st.info("All amounts are zero.")
            return

        fig = self.build_category_breakdown_figure(categories)
        st.plotly_chart(fig, width="stretch", theme="streamlit", key="chart-category-breakdown")

    def build_top_merchants_figure(self, merchants: list[MerchantRanking]) -> go.Figure:
        """Construct the top-merchants horizontal bar ``go.Figure``."""
        top = merchants[: self._config.max_merchants]
        y_labels = [_truncate_merchant_name(m.merchant) for m in top]
        x_values = [float(m.total_amount) for m in top]
        customdata = [
            [
                format_inr(m.total_amount, include_symbol=False, paisa=False),
                m.transaction_count,
            ]
            for m in top
        ]
        bar_color = self._config.color_sequence[0] if self._config.color_sequence else "#1a1a2e"

        fig = go.Figure(
            go.Bar(
                x=x_values,
                y=y_labels,
                orientation="h",
                customdata=customdata,
                hovertemplate=(
                    "<b>%{y}</b><br>₹%{customdata[0]} across %{customdata[1]} transactions"
                    "<extra></extra>"
                ),
                marker={"color": bar_color},
            )
        )
        fig.update_layout(
            height=max(self._config.chart_height, len(top) * 40 + 60),
            margin={"l": 10, "r": 20, "t": 30, "b": 10},
            showlegend=False,
            xaxis={"showgrid": True, "gridcolor": "rgba(0,0,0,0.05)"},
            yaxis={"autorange": "reversed"},
        )
        return fig

    def render_top_merchants(self, merchants: list[MerchantRanking]) -> None:
        """Render the top-merchants horizontal bar chart or an empty-state placeholder."""
        if not merchants:
            st.info("No merchant spending to display.")
            return

        if sum((m.total_amount for m in merchants), Decimal("0")) <= Decimal("0"):
            st.info("All amounts are zero.")
            return

        fig = self.build_top_merchants_figure(merchants)
        st.plotly_chart(fig, width="stretch", theme="streamlit", key="chart-top-merchants")

    def render_all(
        self,
        monthly: list[MonthlyMetrics],
        categories: list[CategoryRanking],
        merchants: list[MerchantRanking],
    ) -> None:
        """Render the default 2-column top row plus full-width bottom merchant chart."""
        left_col, right_col = st.columns([2, 1])
        with left_col:
            self.render_spending_trend(monthly)
        with right_col:
            self.render_category_breakdown(categories)
        self.render_top_merchants(merchants)
