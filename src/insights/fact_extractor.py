"""Quantitative fact manifest builder for LLM insight generation.

This module aggregates the deterministic analytical outputs of:
- Task 5.3 (metrics_calculator: MonthlyMetrics, category totals, net cashflow)
- Task 5.4 (rankings: MerchantRanking, CategoryRanking, MoMMover, DistributionStats, HHI)
- Task 4.4 (projections: AnnualProjection, recurring expenditure share)

into a single, immutable FactManifest.

Architectural Principle:
LLMs hallucinate arithmetic and aggregation when processing raw transaction streams.
By pre-computing all totals, rankings, distributions, and concentration indices in
pure Python, the FactManifest acts as an audited, verified contract of ground-truth
facts. The LLM's role in Task 6.2 is strictly confined to narrating, interpreting,
and synthesizing actionable recommendations from this structured manifest.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.analytics.projections import AnnualProjection
from src.analytics.rankings import (
    CategoryRanking,
    DistributionStats,
    MerchantRanking,
    MoMMover,
    RankingsEngine,
)
from src.models.metrics import MonthlyMetrics
from src.models.transaction import Transaction, TransactionCategory


class FactManifest(BaseModel):
    """Immutable, serializable contract of verified financial facts for insight generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # --- Period ---
    period_start: date = Field(description="First calendar date covered by the analyzed period")
    period_end: date = Field(description="Last calendar date covered by the analyzed period")
    months_covered: int = Field(ge=1, description="Number of calendar months evaluated")

    # --- Aggregate totals (from MonthlyMetrics) ---
    total_income: Decimal = Field(
        description="Total income received across all months (positive Decimal)"
    )
    total_expenses: Decimal = Field(
        description="Total consumption expenses across all months (positive Decimal)"
    )
    net_cashflow: Decimal = Field(
        description="Net cashflow: total_income - total_expenses (signed Decimal)"
    )
    avg_monthly_expenses: Decimal = Field(
        description="Average monthly expenses: total_expenses / months_covered"
    )
    avg_monthly_income: Decimal = Field(
        description="Average monthly income: total_income / months_covered"
    )

    # --- Category rankings (from rankings.py) ---
    top_categories: list[CategoryRanking] = Field(
        description="Ranked list of top spending categories"
    )
    category_percentages_sum_to_100: bool = Field(
        description="True if top_categories represents the complete category set summing to 100%"
    )

    # --- Merchant rankings (from rankings.py) ---
    top_merchants: list[MerchantRanking] = Field(
        description="Ranked list of top spending merchants"
    )
    unknown_merchant_percentage: float = Field(
        ge=0.0,
        le=100.0,
        description="Share of total expenses where merchant attribution is missing",
    )

    # --- MoM movers (from rankings.py) ---
    mom_movers: list[MoMMover] = Field(
        description="Top month-over-month category movers sorted by absolute change magnitude"
    )

    # --- Distribution (from rankings.py) ---
    distribution: DistributionStats = Field(
        description="Statistical distribution and percentiles of expense transaction amounts"
    )

    # --- Concentration (from rankings.py) ---
    merchant_hhi: float = Field(
        ge=0.0,
        le=10000.0,
        description="Herfindahl-Hirschman Index on 0-10,000 scale quantifying merchant concentration",
    )
    hhi_interpretation: str = Field(
        description="HHI concentration category: 'competitive', 'moderate', or 'concentrated'"
    )

    # --- Recurring summary (from projections.py) ---
    recurring_count: int = Field(
        ge=0, description="Total number of active recurring expense patterns detected"
    )
    recurring_annualized_total: Decimal = Field(
        description="Total annualized projected cost of recurring expenses"
    )
    recurring_share_of_expenses: float = Field(
        ge=0.0,
        le=100.0,
        description="Percentage of annualized expenses consumed by recurring commitments",
    )

    # --- Data quality flags ---
    has_unknown_merchants: bool = Field(
        description="Flag set to True if unknown_merchant_percentage exceeds 10%"
    )
    has_partial_months: bool = Field(
        description="Flag indicating whether statement begins or ends mid-month"
    )
    excluded_categories: list[TransactionCategory] = Field(
        description="List of categories excluded from consumption spending (e.g. TRANSFER, SAVINGS)"
    )

    @property
    def is_usable(self) -> bool:
        """Return True if the manifest contains non-zero expenses and valid period coverage."""
        return self.total_expenses > Decimal("0") and self.months_covered >= 1


def _last_day_of_month(year: int, month: int) -> date:
    """Return the last calendar date for the given year and month."""
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


class FactExtractor:
    """Extracts, bounds, and structures pre-computed financial metrics into a FactManifest."""

    def __init__(
        self,
        *,
        top_categories: int = 5,
        top_merchants: int = 10,
        top_movers: int = 5,
    ) -> None:
        """Initialize FactExtractor.

        Args:
            top_categories: Number of top categories to capture in manifest (default 5).
            top_merchants: Number of top merchants to capture in manifest (default 10).
            top_movers: Number of top month-over-month movers to capture (default 5).

        Raises:
            ValueError: If any top_ parameter is less than 1.
        """
        if top_categories < 1:
            raise ValueError(f"top_categories must be >= 1, got: {top_categories}")
        if top_merchants < 1:
            raise ValueError(f"top_merchants must be >= 1, got: {top_merchants}")
        if top_movers < 1:
            raise ValueError(f"top_movers must be >= 1, got: {top_movers}")

        self.top_categories = top_categories
        self.top_merchants = top_merchants
        self.top_movers = top_movers

    def extract(
        self,
        *,
        monthly: list[MonthlyMetrics],
        rankings: RankingsEngine,
        transactions: list[Transaction],
        recurring_projections: list[AnnualProjection],
        period_start: date | None = None,
        period_end: date | None = None,
        excluded_categories: list[TransactionCategory] | None = None,
    ) -> FactManifest:
        """Extract all quantitative facts into an immutable FactManifest.

        Args:
            monthly: Chronologically ordered MonthlyMetrics instances from Task 5.3.
            rankings: Configured RankingsEngine instance from Task 5.4.
            transactions: Cleaned transaction stream (post Tasks 5.1/5.2).
            recurring_projections: List of AnnualProjection models from Task 4.4.
            period_start: Optional explicit statement start date for partial-month detection.
            period_end: Optional explicit statement end date for partial-month detection.
            excluded_categories: Optional list of non-consumption categories.

        Returns:
            Validated, frozen FactManifest ready for LLM prompt construction.

        Raises:
            ValueError: If monthly or transactions lists are empty.
        """
        if not monthly:
            raise ValueError("Cannot build manifest from empty monthly metrics")
        if not transactions:
            raise ValueError(
                "Cannot build manifest with non-empty monthly metrics and empty transactions"
            )

        months_covered = len(monthly)
        first_m = monthly[0]
        last_m = monthly[-1]

        # Determine effective period dates
        effective_start = (
            period_start if period_start is not None else date(first_m.year, first_m.month, 1)
        )
        effective_end = (
            period_end if period_end is not None else _last_day_of_month(last_m.year, last_m.month)
        )

        # Detect partial months if explicit boundary dates are supplied
        has_partial_months = False
        if period_start is not None and period_start.day != 1:
            has_partial_months = True
        if period_end is not None:
            expected_last_day = _last_day_of_month(period_end.year, period_end.month).day
            if period_end.day != expected_last_day:
                has_partial_months = True

        # Aggregate overall totals
        total_income = sum((m.total_income for m in monthly), Decimal("0.00"))
        total_expenses = sum((m.total_expenses for m in monthly), Decimal("0.00"))
        net_cashflow = total_income - total_expenses

        months_dec = Decimal(months_covered)
        avg_monthly_expenses = (total_expenses / months_dec).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        avg_monthly_income = (total_income / months_dec).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        # Category rankings
        all_categories = rankings.rank_categories(transactions)
        top_cats = all_categories[: self.top_categories]
        if all_categories and len(top_cats) == len(all_categories):
            category_percentages_sum_to_100 = (
                abs(sum(c.percentage_of_total for c in top_cats) - 100.0) < 0.01
            )
        else:
            category_percentages_sum_to_100 = False

        # Merchant rankings
        all_merchants = rankings.rank_merchants(transactions)
        top_merchants = all_merchants[: self.top_merchants]

        # Excluded categories reference
        ex_cats = (
            excluded_categories
            if excluded_categories is not None
            else [TransactionCategory.TRANSFER, TransactionCategory.SAVINGS]
        )
        ex_set = set(ex_cats)

        # Unknown merchant percentage from raw expense transactions
        expense_txs = [
            t for t in transactions if t.amount < Decimal("0") and t.category not in ex_set
        ]
        if total_expenses > Decimal("0"):
            unknown_expense = sum(
                (
                    abs(t.amount)
                    for t in expense_txs
                    if t.merchant is None or not t.merchant.strip()
                ),
                Decimal("0.00"),
            )
            raw_unknown_pct = float((unknown_expense * Decimal("100")) / total_expenses)
            unknown_merchant_percentage = round(raw_unknown_pct, 2)
        else:
            unknown_merchant_percentage = 0.0

        has_unknown_merchants = unknown_merchant_percentage > 10.0

        # Month-over-month movers
        all_movers = rankings.month_over_month(monthly)
        top_movers = all_movers[: self.top_movers]

        # Statistical distribution
        distribution = rankings.distribution(transactions)

        # Concentration (HHI)
        merchant_hhi = rankings.concentration_hhi(transactions)
        if merchant_hhi < 1500.0:
            hhi_interpretation = "competitive"
        elif merchant_hhi < 2500.0:
            hhi_interpretation = "moderate"
        else:
            hhi_interpretation = "concentrated"

        # Recurring expenses summary
        recurring_count = len(recurring_projections)
        recurring_annualized_total = sum(
            (p.annualized_amount for p in recurring_projections), Decimal("0.00")
        )

        if total_expenses > Decimal("0"):
            annualized_expenses = total_expenses * Decimal("12") / months_dec
            raw_share = float((recurring_annualized_total * Decimal("100")) / annualized_expenses)
            clamped_share = min(100.0, max(0.0, raw_share))
            recurring_share_of_expenses = round(clamped_share, 2)
        else:
            recurring_share_of_expenses = 0.0

        return FactManifest(
            period_start=effective_start,
            period_end=effective_end,
            months_covered=months_covered,
            total_income=total_income,
            total_expenses=total_expenses,
            net_cashflow=net_cashflow,
            avg_monthly_expenses=avg_monthly_expenses,
            avg_monthly_income=avg_monthly_income,
            top_categories=top_cats,
            category_percentages_sum_to_100=category_percentages_sum_to_100,
            top_merchants=top_merchants,
            unknown_merchant_percentage=unknown_merchant_percentage,
            mom_movers=top_movers,
            distribution=distribution,
            merchant_hhi=merchant_hhi,
            hhi_interpretation=hhi_interpretation,
            recurring_count=recurring_count,
            recurring_annualized_total=recurring_annualized_total,
            recurring_share_of_expenses=recurring_share_of_expenses,
            has_unknown_merchants=has_unknown_merchants,
            has_partial_months=has_partial_months,
            excluded_categories=ex_cats,
        )

    def to_prompt_dict(self, manifest: FactManifest) -> dict[str, Any]:
        """Serialize a FactManifest into a JSON-safe dictionary for LLM prompts.

        Converts Decimal instances to string representations and date instances to ISO strings,
        preventing json.dumps() serialization errors.

        Args:
            manifest: FactManifest instance to serialize.

        Returns:
            Dictionary safe for direct serialization with standard json.dumps().
        """
        return manifest.model_dump(mode="json")
