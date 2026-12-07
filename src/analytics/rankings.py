"""Rankings, movers, and distribution statistics layer.

This module consumes cleaned transactions and MonthlyMetrics from upstream analytics
(Tasks 5.1-5.3) to compute:
1. Merchant Rankings: Top spending destinations aggregated by canonical merchant name.
2. Category Rankings: Top expense categories with transaction counts and merchant counts.
3. Month-over-Month Movers: Percentage and absolute shifts between consecutive months.
4. Statistical Distributions: Median, mean, standard deviation, and percentiles (P50, P90,
   P95, P99) of expense amounts.
5. Concentration Index (HHI): Herfindahl-Hirschman Index quantifying merchant concentration.

Financial Domain Principles:
- Canonical Merchant Aggregation:
  * Groups by normalized merchant name (from entity resolution) rather than raw narration tokens
    so variations like SWIGGY, swiggy@ybl, and SWIGGY*ORDER123 consolidate under one entity.
- Herfindahl-Hirschman Index (HHI):
  * Computed as sum(share_i^2) * 10,000 where share_i is the fractional share of expenses.
  * HHI < 1,500: Low concentration (expenses spread across diverse merchants).
  * HHI 1,500 - 2,500: Moderate concentration.
  * HHI > 2,500: High concentration (spending dominated by a few key merchants).
- MoM Direction & Division by Zero:
  * If previous_month_total == 0, percentage_change is set to None to avoid division by zero,
    while absolute_change and direction ("up") accurately communicate the spending surge.
- Percentile Linear Interpolation:
  * Linear interpolation (v = p * (n - 1)) avoids sample-size distortion on small transaction sets.

Integration Contract (Downstream Insights Engine):
    ```python
    engine = RankingsEngine(top_n=5)
    top_merchants = engine.rank_merchants(clean_transactions)
    top_categories = engine.rank_categories(clean_transactions)
    movers = engine.month_over_month(monthly_metrics)
    dist = engine.distribution(clean_transactions)
    hhi = engine.concentration_hhi(clean_transactions)
    ```
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.models.metrics import MonthlyMetrics
from src.models.transaction import Transaction, TransactionCategory


class MerchantRanking(BaseModel):
    """Ranked merchant entry reflecting spending concentration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    merchant: str = Field(description="Canonical merchant name or 'Unknown'")
    category: TransactionCategory = Field(
        description="Associated expense category for this merchant group"
    )
    total_amount: Decimal = Field(
        description="Total expense amount spent at this merchant (positive Decimal)"
    )
    transaction_count: int = Field(
        ge=1, description="Number of transactions associated with this merchant"
    )
    percentage_of_total: float = Field(
        ge=0.0,
        le=100.0,
        description="Percentage share of total expenses across all ranked merchants",
    )
    rank: int = Field(ge=1, description="1-based rank (1 is highest spending)")

    @property
    def is_top_3(self) -> bool:
        """Return True if merchant ranks in the top 3."""
        return self.rank <= 3


class CategoryRanking(BaseModel):
    """Ranked category entry reflecting expenditure volume."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(description="Expense category")
    total_amount: Decimal = Field(
        description="Total expense amount in this category (positive Decimal)"
    )
    transaction_count: int = Field(ge=1, description="Number of transactions in this category")
    percentage_of_total: float = Field(
        ge=0.0,
        le=100.0,
        description="Percentage share of total expenses across all ranked categories",
    )
    rank: int = Field(ge=1, description="1-based rank (1 is highest spending)")
    merchant_count: int = Field(ge=1, description="Distinct merchant count in this category")


class MoMMover(BaseModel):
    """Month-over-month expenditure change for a specific category."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(description="Evaluated expense category")
    current_year: int = Field(description="Calendar year of the current month")
    current_month: int = Field(ge=1, le=12, description="Calendar month of the current month")
    current_month_total: Decimal = Field(
        description="Expense total in the current month (positive Decimal)"
    )
    previous_month_total: Decimal = Field(
        description="Expense total in the previous month (positive Decimal)"
    )
    absolute_change: Decimal = Field(
        description="Signed difference: current_month_total - previous_month_total"
    )
    percentage_change: float | None = Field(
        default=None,
        description="Percentage change relative to previous month (None if previous is zero)",
    )
    direction: str = Field(description="Direction of change: 'up', 'down', or 'flat'")


class DistributionStats(BaseModel):
    """Statistical distribution of expense transaction amounts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    count: int = Field(ge=0, description="Total number of expense transactions analyzed")
    mean: Decimal = Field(description="Arithmetic mean of expense amounts")
    median: Decimal = Field(description="Median expense amount")
    std: Decimal = Field(description="Sample standard deviation of expense amounts")
    p50: Decimal = Field(description="50th percentile (median) expense amount")
    p90: Decimal = Field(description="90th percentile expense amount")
    p95: Decimal = Field(description="95th percentile expense amount")
    p99: Decimal = Field(description="99th percentile expense amount")
    min: Decimal = Field(description="Minimum expense amount")
    max: Decimal = Field(description="Maximum expense amount")
    total: Decimal = Field(description="Total sum of all expense amounts")


def _linear_percentile(sorted_vals: list[float], p: float) -> float:
    """Calculate percentile using linear interpolation between closest ranks."""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return sorted_vals[0]
    v = p * (n - 1)
    i = int(v)
    f = v - i
    if i >= n - 1:
        return sorted_vals[-1]
    return sorted_vals[i] + f * (sorted_vals[i + 1] - sorted_vals[i])


class RankingsEngine:
    """Computes merchant rankings, category rankings, MoM movers, and distributions."""

    def __init__(
        self,
        *,
        top_n: int = 10,
        min_transactions_for_merchant: int = 1,
    ) -> None:
        """Initialize RankingsEngine.

        Args:
            top_n: Number of ranked entries to return (default 10).
            min_transactions_for_merchant: Minimum transaction count required for a
                merchant to be included in rankings (default 1).

        Raises:
            ValueError: If top_n < 1 or min_transactions_for_merchant < 1.
        """
        if top_n < 1:
            raise ValueError(f"top_n must be >= 1, got: {top_n}")
        if min_transactions_for_merchant < 1:
            raise ValueError(
                f"min_transactions_for_merchant must be >= 1, got: {min_transactions_for_merchant}"
            )

        self.top_n = top_n
        self.min_transactions_for_merchant = min_transactions_for_merchant

    def rank_merchants(self, transactions: list[Transaction]) -> list[MerchantRanking]:
        """Rank merchants by total expenditure descending.

        Args:
            transactions: Cleaned transaction stream.

        Returns:
            List of MerchantRanking entries truncated to top_n.
        """
        # Filter to expenses excluding transfers and savings
        expenses = [
            t
            for t in transactions
            if t.amount < Decimal("0")
            and t.category not in {TransactionCategory.TRANSFER, TransactionCategory.SAVINGS}
        ]
        if not expenses:
            return []

        # Group by (merchant, category)
        groups: dict[tuple[str, TransactionCategory], list[Transaction]] = defaultdict(list)
        for t in expenses:
            m = t.merchant.strip() if t.merchant and t.merchant.strip() else "Unknown"
            groups[(m, t.category)].append(t)

        # Filter by minimum transactions threshold
        filtered_groups = [
            (key, txs)
            for key, txs in groups.items()
            if len(txs) >= self.min_transactions_for_merchant
        ]
        if not filtered_groups:
            return []

        # Compute totals per group
        group_totals: list[tuple[str, TransactionCategory, Decimal, int]] = []
        for (m, cat), txs in filtered_groups:
            tot = sum((abs(t.amount) for t in txs), Decimal("0.00"))
            group_totals.append((m, cat, tot, len(txs)))

        # Sort descending by total amount, tiebreak deterministically by (merchant, category)
        group_totals.sort(key=lambda x: (-x[2], x[0], x[1].value))

        grand_total = sum((item[2] for item in group_totals), Decimal("0.00"))
        if grand_total == Decimal("0"):
            return []

        quantize_exp = Decimal("0.01")
        target_sum = Decimal("100.00")

        pct_items: list[tuple[str, TransactionCategory, Decimal, int, Decimal]] = []
        for m, cat, tot, cnt in group_totals:
            raw_pct = (tot * Decimal("100") / grand_total).quantize(
                quantize_exp, rounding=ROUND_HALF_UP
            )
            pct_items.append((m, cat, tot, cnt, raw_pct))

        # Adjust largest entry (index 0) to absorb rounding residual
        current_sum = sum(p for _, _, _, _, p in pct_items)
        residual = target_sum - current_sum
        if residual != Decimal("0") and pct_items:
            first = pct_items[0]
            pct_items[0] = (first[0], first[1], first[2], first[3], first[4] + residual)

        rankings: list[MerchantRanking] = []
        for rank, (m, cat, tot, cnt, pct) in enumerate(pct_items[: self.top_n], start=1):
            rankings.append(
                MerchantRanking(
                    merchant=m,
                    category=cat,
                    total_amount=tot,
                    transaction_count=cnt,
                    percentage_of_total=round(float(pct), 2),
                    rank=rank,
                )
            )

        return rankings

    def rank_categories(self, transactions: list[Transaction]) -> list[CategoryRanking]:
        """Rank expense categories by total expenditure descending.

        Args:
            transactions: Cleaned transaction stream.

        Returns:
            List of CategoryRanking entries truncated to top_n.
        """
        expenses = [
            t
            for t in transactions
            if t.amount < Decimal("0")
            and t.category not in {TransactionCategory.TRANSFER, TransactionCategory.SAVINGS}
        ]
        if not expenses:
            return []

        cat_groups: dict[TransactionCategory, list[Transaction]] = defaultdict(list)
        for t in expenses:
            cat_groups[t.category].append(t)

        cat_totals: list[tuple[TransactionCategory, Decimal, int, int]] = []
        for cat, txs in cat_groups.items():
            tot = sum((abs(t.amount) for t in txs), Decimal("0.00"))
            distinct_merchants = len(
                {
                    t.merchant.strip() if t.merchant and t.merchant.strip() else "Unknown"
                    for t in txs
                }
            )
            cat_totals.append((cat, tot, len(txs), distinct_merchants))

        # Sort descending by total amount, tiebreak by category name ascending
        cat_totals.sort(key=lambda x: (-x[1], x[0].value))

        grand_total = sum((item[1] for item in cat_totals), Decimal("0.00"))
        if grand_total == Decimal("0"):
            return []

        quantize_exp = Decimal("0.01")
        target_sum = Decimal("100.00")

        pct_items: list[tuple[TransactionCategory, Decimal, int, int, Decimal]] = []
        for cat, tot, cnt, m_cnt in cat_totals:
            raw_pct = (tot * Decimal("100") / grand_total).quantize(
                quantize_exp, rounding=ROUND_HALF_UP
            )
            pct_items.append((cat, tot, cnt, m_cnt, raw_pct))

        # Adjust largest category to absorb rounding residual
        current_sum = sum(p for _, _, _, _, p in pct_items)
        residual = target_sum - current_sum
        if residual != Decimal("0") and pct_items:
            first = pct_items[0]
            pct_items[0] = (first[0], first[1], first[2], first[3], first[4] + residual)

        rankings: list[CategoryRanking] = []
        for rank, (cat, tot, cnt, m_cnt, pct) in enumerate(pct_items[: self.top_n], start=1):
            rankings.append(
                CategoryRanking(
                    category=cat,
                    total_amount=tot,
                    transaction_count=cnt,
                    percentage_of_total=round(float(pct), 2),
                    rank=rank,
                    merchant_count=m_cnt,
                )
            )

        return rankings

    def month_over_month(self, monthly: list[MonthlyMetrics]) -> list[MoMMover]:
        """Compute month-over-month category spending changes between consecutive months.

        Args:
            monthly: Chronologically ordered list of MonthlyMetrics from Task 5.3.

        Returns:
            List of MoMMover entries sorted by absolute change descending.
        """
        if len(monthly) < 2:
            return []

        movers: list[MoMMover] = []

        for i in range(len(monthly) - 1):
            prev = monthly[i]
            curr = monthly[i + 1]

            prev_map = {cb.category: cb.total for cb in prev.by_category}
            curr_map = {cb.category: cb.total for cb in curr.by_category}

            all_cats = sorted(set(prev_map.keys()) | set(curr_map.keys()), key=lambda c: c.value)

            for cat in all_cats:
                prev_total = prev_map.get(cat, Decimal("0.00"))
                curr_total = curr_map.get(cat, Decimal("0.00"))
                absolute_change = curr_total - prev_total

                if prev_total > Decimal("0"):
                    raw_pct = float((absolute_change * Decimal("100")) / prev_total)
                    percentage_change: float | None = round(raw_pct, 2)
                else:
                    percentage_change = None

                if absolute_change > Decimal("0"):
                    direction = "up"
                elif absolute_change < Decimal("0"):
                    direction = "down"
                else:
                    direction = "flat"

                movers.append(
                    MoMMover(
                        category=cat,
                        current_year=curr.year,
                        current_month=curr.month,
                        current_month_total=curr_total,
                        previous_month_total=prev_total,
                        absolute_change=absolute_change,
                        percentage_change=percentage_change,
                        direction=direction,
                    )
                )

        # Sort by absolute change magnitude descending, tiebreak by category name ascending
        movers.sort(key=lambda m: (-abs(m.absolute_change), m.category.value))
        return movers

    def distribution(self, transactions: list[Transaction]) -> DistributionStats:
        """Compute statistical distribution and percentiles of expense transaction amounts.

        Args:
            transactions: Cleaned transaction stream.

        Returns:
            DistributionStats with percentiles calculated via linear interpolation.
        """
        expenses = [
            abs(t.amount)
            for t in transactions
            if t.amount < Decimal("0")
            and t.category not in {TransactionCategory.TRANSFER, TransactionCategory.SAVINGS}
        ]

        if not expenses:
            zero = Decimal("0.00")
            return DistributionStats(
                count=0,
                mean=zero,
                median=zero,
                std=zero,
                p50=zero,
                p90=zero,
                p95=zero,
                p99=zero,
                min=zero,
                max=zero,
                total=zero,
            )

        n = len(expenses)
        total_dec = sum(expenses, Decimal("0.00"))
        float_vals = sorted([float(x) for x in expenses])

        mean_val = float(total_dec) / n
        std_val = statistics.stdev(float_vals) if n > 1 else 0.0

        p50_val = _linear_percentile(float_vals, 0.50)
        p90_val = _linear_percentile(float_vals, 0.90)
        p95_val = _linear_percentile(float_vals, 0.95)
        p99_val = _linear_percentile(float_vals, 0.99)
        min_val = float_vals[0]
        max_val = float_vals[-1]

        quantize_exp = Decimal("0.01")
        return DistributionStats(
            count=n,
            mean=Decimal(f"{mean_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            median=Decimal(f"{p50_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            std=Decimal(f"{std_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            p50=Decimal(f"{p50_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            p90=Decimal(f"{p90_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            p95=Decimal(f"{p95_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            p99=Decimal(f"{p99_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            min=Decimal(f"{min_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            max=Decimal(f"{max_val:.6f}").quantize(quantize_exp, rounding=ROUND_HALF_UP),
            total=total_dec.quantize(quantize_exp, rounding=ROUND_HALF_UP),
        )

    def concentration_hhi(self, transactions: list[Transaction]) -> float:
        """Calculate Herfindahl-Hirschman Index (HHI) for merchant concentration.

        Scale: 0 to 10,000.
        - HHI < 1,500: Low concentration (spending spread across diverse merchants)
        - 1,500 - 2,500: Moderate concentration
        - HHI > 2,500: High concentration (spending dominated by a few key merchants)

        Args:
            transactions: Cleaned transaction stream.

        Returns:
            HHI score as float rounded to 2 decimal places.
        """
        expenses = [
            t
            for t in transactions
            if t.amount < Decimal("0")
            and t.category not in {TransactionCategory.TRANSFER, TransactionCategory.SAVINGS}
        ]
        if not expenses:
            return 0.0

        merchant_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for t in expenses:
            m = t.merchant.strip() if t.merchant and t.merchant.strip() else "Unknown"
            merchant_totals[m] += abs(t.amount)

        grand_total = sum(merchant_totals.values(), Decimal("0.00"))
        if grand_total == Decimal("0"):
            return 0.0

        shares = [float(tot / grand_total) for tot in merchant_totals.values()]
        hhi = sum(s * s for s in shares) * 10000.0
        return round(hhi, 2)
