"""Core financial aggregation engine for monthly metrics and category breakdowns.

This module consumes cleaned transactions (after transfer filtering in Task 5.1 and refund
offsetting in Task 5.2) and produces canonical MonthlyMetrics, CategoryBreakdown models,
and supporting aggregates used by the downstream insights and reporting layers.

Financial Accounting Principles:
1. Canonical Sign Convention:
   - Inflow / Income: Stored in Transaction as positive Decimal.
   - Outflow / Expense: Stored in Transaction as negative Decimal.
   - Aggregated total_income: Positive Decimal magnitude.
   - Aggregated total_expenses: Positive Decimal magnitude (e.g., ₹5,000 spent -> Decimal("5000.00")).
   - Net Cashflow: Signed Decimal equal to total_income - total_expenses.
2. Consumption vs Movement (Excluded Categories):
   - TRANSFER and SAVINGS transactions do not represent consumption of goods or services.
     Transferring funds between accounts or shifting funds to a fixed deposit is balance sheet
     restructuring, not an expense. These categories are excluded by default from spending totals.
3. Category Percentage Rounding & Residual Adjustment:
   - When rounding category shares to 2 decimal places, rounding residuals can produce sums of
     99.99% or 100.01%. Standard financial accounting practice adjusts the largest category to
     absorb the residual, ensuring visible category breakdowns sum to exactly 100.00%.
4. No Extrapolation on Partial Months:
   - Aggregations over partial statement ranges (e.g., statement covering 15 days) report
     the exact observed activity. Extrapolating to full-month figures would fabricate data.

Integration Contract (Downstream Analytics Pipeline):
    ```python
    # 1. Clean transactions via transfer filter and refund offsetter:
    #    clean_txs = transfer_filter.filter_and_clean(raw_txs)
    #    matches = refund_offsetter.offset(clean_txs)
    #    final_txs = refund_offsetter.apply_offsets(clean_txs, matches)
    # 2. Compute canonical monthly metrics:
    #    calculator = MetricsCalculator()
    #    monthly_metrics = calculator.calculate_monthly(final_txs, 2024, 1)
    #    metrics_range = calculator.calculate_range(final_txs, start_date, end_date)
    # 3. Downstream InsightsEngine evaluates metrics_range for cashflow health and anomalies.
    ```
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.models.metrics import CategoryBreakdown, MonthlyMetrics
from src.models.transaction import Transaction, TransactionCategory


class AggregationConfig(BaseModel):
    """Configurable policy for transaction filtering and metric aggregation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    excluded_categories: frozenset[TransactionCategory] = frozenset(
        {
            TransactionCategory.TRANSFER,
            TransactionCategory.SAVINGS,
        }
    )
    include_income_categories: frozenset[TransactionCategory] = frozenset(
        {
            TransactionCategory.INCOME,
        }
    )
    round_to: int = Field(
        default=2,
        ge=0,
        le=6,
        description="Decimal places for rounding percentage breakdowns (default 2 for paisa)",
    )


class MetricsCalculator:
    """Calculates canonical monthly financial metrics and category breakdowns."""

    def __init__(self, config: AggregationConfig | None = None) -> None:
        """Initialize MetricsCalculator.

        Args:
            config: Optional AggregationConfig overriding default category exclusions.
        """
        self.config = config if config is not None else AggregationConfig()

    def calculate_monthly(
        self,
        transactions: list[Transaction],
        year: int,
        month: int,
    ) -> MonthlyMetrics:
        """Aggregate transactions for a specific calendar month.

        Args:
            transactions: List of canonical Transaction objects.
            year: Calendar year (1900-2100).
            month: Calendar month (1-12).

        Returns:
            MonthlyMetrics instance with validated net cashflow and category breakdowns.

        Raises:
            ValueError: If month or year are outside valid ranges.
        """
        if not (1 <= month <= 12):
            raise ValueError(f"Month must be between 1 and 12, got: {month}")
        if not (1900 <= year <= 2100):
            raise ValueError(f"Year must be between 1900 and 2100, got: {year}")

        # Step 1: Filter to target month
        month_txs = [t for t in transactions if t.date.year == year and t.date.month == month]

        # Step 2: Partition into income and expenses
        income_txs: list[Transaction] = []
        expense_txs: list[Transaction] = []

        for t in month_txs:
            if t.amount > Decimal("0") and t.category in self.config.include_income_categories:
                income_txs.append(t)
            elif t.amount < Decimal("0") and t.category not in self.config.excluded_categories:
                expense_txs.append(t)

        # Step 3: Compute totals
        total_income = sum((t.amount for t in income_txs), Decimal("0.00"))
        total_expenses = sum((abs(t.amount) for t in expense_txs), Decimal("0.00"))
        net_cashflow = total_income - total_expenses
        transaction_count = len(income_txs) + len(expense_txs)

        # Step 4: Build CategoryBreakdown list
        by_category: list[CategoryBreakdown] = []

        if total_expenses > Decimal("0"):
            expense_groups: dict[TransactionCategory, list[Transaction]] = defaultdict(list)
            for t in expense_txs:
                expense_groups[t.category].append(t)

            quantize_exp = Decimal("10") ** -self.config.round_to
            cat_temps: list[tuple[TransactionCategory, Decimal, int, Decimal]] = []

            for cat, cat_txs in expense_groups.items():
                cat_total = sum((abs(t.amount) for t in cat_txs), Decimal("0.00"))
                cat_count = len(cat_txs)
                raw_pct = (cat_total * Decimal("100")) / total_expenses
                pct_dec = raw_pct.quantize(quantize_exp, rounding=ROUND_HALF_UP)
                cat_temps.append((cat, cat_total, cat_count, pct_dec))

            # Sort descending by total, breaking ties deterministically by category name
            cat_temps.sort(key=lambda x: (-x[1], x[0].value))

            # Adjust largest category to absorb rounding residuals
            target_sum = Decimal("100").quantize(quantize_exp)
            current_sum = sum((item[3] for item in cat_temps), Decimal("0").quantize(quantize_exp))
            residual = target_sum - current_sum

            if residual != Decimal("0") and cat_temps:
                largest = cat_temps[0]
                adjusted_pct = largest[3] + residual
                cat_temps[0] = (
                    largest[0],
                    largest[1],
                    largest[2],
                    adjusted_pct,
                )

            for cat, cat_total, cat_count, pct_dec in cat_temps:
                by_category.append(
                    CategoryBreakdown(
                        category=cat,
                        total=cat_total,
                        count=cat_count,
                        percentage=round(float(pct_dec), self.config.round_to),
                    )
                )

        # Step 5: Construct and validate MonthlyMetrics
        return MonthlyMetrics(
            year=year,
            month=month,
            total_income=total_income,
            total_expenses=total_expenses,
            net_cashflow=net_cashflow,
            by_category=by_category,
            transaction_count=transaction_count,
        )

    def calculate_range(
        self,
        transactions: list[Transaction],
        start: date,
        end: date,
    ) -> list[MonthlyMetrics]:
        """Aggregate transactions across months in chronological order.

        Args:
            transactions: Canonical Transaction list.
            start: Start date (inclusive).
            end: End date (inclusive).

        Returns:
            List of MonthlyMetrics for each month covered in [start, end].

        Raises:
            ValueError: If start is after end.
        """
        if start > end:
            raise ValueError(f"Start date ({start}) cannot be after end date ({end}).")

        # Restrict transactions to the requested date range
        in_range_txs = [t for t in transactions if start <= t.date <= end]

        result: list[MonthlyMetrics] = []
        cur_year = start.year
        cur_month = start.month

        while (cur_year, cur_month) <= (end.year, end.month):
            metrics = self.calculate_monthly(in_range_txs, cur_year, cur_month)
            result.append(metrics)

            if cur_month == 12:
                cur_year += 1
                cur_month = 1
            else:
                cur_month += 1

        return result

    def calculate_all(self, transactions: list[Transaction]) -> list[MonthlyMetrics]:
        """Aggregate all transactions from the earliest to latest transaction date.

        Args:
            transactions: Canonical Transaction list.

        Returns:
            List of MonthlyMetrics covering all months spanned by transactions, or empty list.
        """
        if not transactions:
            return []

        min_date = min(t.date for t in transactions)
        max_date = max(t.date for t in transactions)
        return self.calculate_range(transactions, min_date, max_date)

    def calculate_yearly_total(
        self,
        transactions: list[Transaction],
        year: int,
    ) -> dict[str, Decimal]:
        """Compute aggregated income, expenses, and net cashflow for a calendar year.

        Convenience aggregator applying the same exclusion rules as calculate_monthly.

        Args:
            transactions: List of canonical Transaction objects.
            year: Calendar year (e.g. 2024).

        Returns:
            Dictionary with 'total_income', 'total_expenses', and 'net_cashflow'.
        """
        year_txs = [t for t in transactions if t.date.year == year]

        income_txs = [
            t
            for t in year_txs
            if t.amount > Decimal("0") and t.category in self.config.include_income_categories
        ]
        expense_txs = [
            t
            for t in year_txs
            if t.amount < Decimal("0") and t.category not in self.config.excluded_categories
        ]

        total_income = sum((t.amount for t in income_txs), Decimal("0.00"))
        total_expenses = sum((abs(t.amount) for t in expense_txs), Decimal("0.00"))
        net_cashflow = total_income - total_expenses

        return {
            "total_income": total_income,
            "total_expenses": total_expenses,
            "net_cashflow": net_cashflow,
        }
