"""Unit tests for the core financial aggregation engine (MetricsCalculator)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from src.analytics.metrics_calculator import AggregationConfig, MetricsCalculator
from src.models.transaction import Transaction, TransactionCategory


def _create_txn(
    txn_id: str,
    amount: Decimal,
    category: TransactionCategory,
    txn_date: date = date(2024, 1, 15),
    description: str = "TRANSACTION",
) -> Transaction:
    """Helper to instantiate canonical Transaction objects."""
    return Transaction(
        id=txn_id,
        date=txn_date,
        amount=amount,
        description=description,
        category=category,
    )


class TestMetricsCalculator:
    """Test suite covering monthly calculations, category breakdowns, and edge cases."""

    def test_basic_monthly_aggregation(self) -> None:
        """Basic monthly aggregation: 2 income (50k, 1k) + 3 expenses (5k, 10k, 2k) -> income=51k, expenses=17k, net=34k, count=5."""
        txs = [
            _create_txn(
                "inc1", Decimal("50000.00"), TransactionCategory.INCOME, date(2024, 1, 1), "SALARY"
            ),
            _create_txn(
                "inc2", Decimal("1000.00"), TransactionCategory.INCOME, date(2024, 1, 5), "INTEREST"
            ),
            _create_txn(
                "exp1",
                Decimal("-5000.00"),
                TransactionCategory.DINING,
                date(2024, 1, 10),
                "RESTAURANT",
            ),
            _create_txn(
                "exp2",
                Decimal("-10000.00"),
                TransactionCategory.GROCERIES,
                date(2024, 1, 12),
                "SUPERMARKET",
            ),
            _create_txn(
                "exp3",
                Decimal("-2000.00"),
                TransactionCategory.TRANSPORT,
                date(2024, 1, 20),
                "METRO PASS",
            ),
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        assert metrics.year == 2024
        assert metrics.month == 1
        assert metrics.total_income == Decimal("51000.00")
        assert metrics.total_expenses == Decimal("17000.00")
        assert metrics.net_cashflow == Decimal("34000.00")
        assert metrics.transaction_count == 5

    def test_category_breakdown_sorting_and_percentages(self) -> None:
        """Category breakdown: sorted descending by total; percentages sum to exactly 100.00."""
        txs = [
            _create_txn("exp1", Decimal("-5000.00"), TransactionCategory.DINING, date(2024, 1, 10)),
            _create_txn(
                "exp2", Decimal("-10000.00"), TransactionCategory.GROCERIES, date(2024, 1, 12)
            ),
            _create_txn(
                "exp3", Decimal("-2000.00"), TransactionCategory.TRANSPORT, date(2024, 1, 20)
            ),
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        # Expected order: GROCERIES (10000), DINING (5000), TRANSPORT (2000)
        assert len(metrics.by_category) == 3
        cats = [cb.category for cb in metrics.by_category]
        assert cats == [
            TransactionCategory.GROCERIES,
            TransactionCategory.DINING,
            TransactionCategory.TRANSPORT,
        ]

        totals = [cb.total for cb in metrics.by_category]
        assert totals == [Decimal("10000.00"), Decimal("5000.00"), Decimal("2000.00")]

        # Total is 17000.
        # GROCERIES: 10000/17000 = 58.8235... -> 58.82%
        # DINING: 5000/17000 = 29.4117... -> 29.41%
        # TRANSPORT: 2000/17000 = 11.7647... -> 11.76%
        # Sum before residual = 99.99%. Residual +0.01 added to largest (GROCERIES -> 58.83%)
        pct_sum = round(sum(cb.percentage for cb in metrics.by_category), 2)
        assert pct_sum == 100.00

    def test_rounding_adjustment_absorbs_residual(self) -> None:
        """Rounding adjustment: amounts that produce recurring decimals absorb residual into largest category."""
        # 3 categories of equal 100.00 spend
        txs = [
            _create_txn("e1", Decimal("-100.00"), TransactionCategory.DINING, date(2024, 1, 1)),
            _create_txn(
                "e2", Decimal("-100.00"), TransactionCategory.ENTERTAINMENT, date(2024, 1, 2)
            ),
            _create_txn("e3", Decimal("-100.00"), TransactionCategory.SHOPPING, date(2024, 1, 3)),
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        # 100/300 = 33.33% each. Sum = 99.99%.
        # Largest category absorbs +0.01 -> 33.34%.
        # Categories sorted by (-total, category.value).
        # Alphabetical tiebreak puts DINING first!
        assert metrics.by_category[0].category == TransactionCategory.DINING
        assert metrics.by_category[0].percentage == 33.34
        assert metrics.by_category[1].percentage == 33.33
        assert metrics.by_category[2].percentage == 33.33

        assert round(sum(cb.percentage for cb in metrics.by_category), 2) == 100.00

    def test_excluded_categories(self) -> None:
        """Excluded categories: TRANSFER and SAVINGS are excluded from total_expenses and transaction_count."""
        txs = [
            _create_txn("t1", Decimal("-5000.00"), TransactionCategory.TRANSFER, date(2024, 1, 5)),
            _create_txn("t2", Decimal("-10000.00"), TransactionCategory.SAVINGS, date(2024, 1, 10)),
            _create_txn("t3", Decimal("-2500.00"), TransactionCategory.SHOPPING, date(2024, 1, 15)),
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        assert metrics.total_expenses == Decimal("2500.00")
        assert metrics.transaction_count == 1
        assert len(metrics.by_category) == 1
        assert metrics.by_category[0].category == TransactionCategory.SHOPPING
        assert metrics.by_category[0].total == Decimal("2500.00")
        assert metrics.by_category[0].percentage == 100.00

    def test_empty_month(self) -> None:
        """Empty month: no transactions -> all zeros, empty by_category, transaction_count=0."""
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly([], 2024, 1)

        assert metrics.year == 2024
        assert metrics.month == 1
        assert metrics.total_income == Decimal("0.00")
        assert metrics.total_expenses == Decimal("0.00")
        assert metrics.net_cashflow == Decimal("0.00")
        assert metrics.by_category == []
        assert metrics.transaction_count == 0

    def test_zero_expenses(self) -> None:
        """Zero expenses: income only -> total_expenses=0, by_category=[], net_cashflow = total_income."""
        txs = [
            _create_txn("inc1", Decimal("75000.00"), TransactionCategory.INCOME, date(2024, 1, 1))
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        assert metrics.total_income == Decimal("75000.00")
        assert metrics.total_expenses == Decimal("0.00")
        assert metrics.net_cashflow == Decimal("75000.00")
        assert metrics.by_category == []
        assert metrics.transaction_count == 1

    def test_partial_month_no_extrapolation(self) -> None:
        """Partial month: transactions only Jan 1-15 -> only observed transactions aggregated."""
        txs = [
            _create_txn("e1", Decimal("-1000.00"), TransactionCategory.DINING, date(2024, 1, 2)),
            _create_txn(
                "e2", Decimal("-2000.00"), TransactionCategory.GROCERIES, date(2024, 1, 14)
            ),
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        assert metrics.total_expenses == Decimal("3000.00")
        assert metrics.transaction_count == 2

    def test_calculate_range(self) -> None:
        """calculate_range: Jan-Mar transactions -> returns 3 MonthlyMetrics in chronological order."""
        txs = [
            _create_txn("j1", Decimal("-1000.00"), TransactionCategory.DINING, date(2024, 1, 10)),
            _create_txn("f1", Decimal("-2000.00"), TransactionCategory.DINING, date(2024, 2, 15)),
            _create_txn("m1", Decimal("-3000.00"), TransactionCategory.DINING, date(2024, 3, 20)),
        ]
        calc = MetricsCalculator()
        results = calc.calculate_range(txs, date(2024, 1, 1), date(2024, 3, 31))

        assert len(results) == 3
        assert [r.month for r in results] == [1, 2, 3]
        assert results[0].total_expenses == Decimal("1000.00")
        assert results[1].total_expenses == Decimal("2000.00")
        assert results[2].total_expenses == Decimal("3000.00")

    def test_year_boundary_range(self) -> None:
        """Year boundary: Dec 2023 - Jan 2024 range -> returns 2 MonthlyMetrics."""
        txs = [
            _create_txn(
                "d1", Decimal("-4000.00"), TransactionCategory.SHOPPING, date(2023, 12, 25)
            ),
            _create_txn("j1", Decimal("-5000.00"), TransactionCategory.SHOPPING, date(2024, 1, 5)),
        ]
        calc = MetricsCalculator()
        results = calc.calculate_range(txs, date(2023, 12, 1), date(2024, 1, 31))

        assert len(results) == 2
        assert (results[0].year, results[0].month) == (2023, 12)
        assert results[0].total_expenses == Decimal("4000.00")
        assert (results[1].year, results[1].month) == (2024, 1)
        assert results[1].total_expenses == Decimal("5000.00")

    def test_calculate_yearly_total(self) -> None:
        """calculate_yearly_total: sums across all months, applies exclusion rules."""
        txs = [
            _create_txn("inc1", Decimal("100000.00"), TransactionCategory.INCOME, date(2024, 1, 1)),
            _create_txn("exp1", Decimal("-20000.00"), TransactionCategory.RENT, date(2024, 1, 5)),
            _create_txn(
                "trans", Decimal("-50000.00"), TransactionCategory.TRANSFER, date(2024, 2, 10)
            ),
            _create_txn("inc2", Decimal("100000.00"), TransactionCategory.INCOME, date(2024, 6, 1)),
            _create_txn("exp2", Decimal("-30000.00"), TransactionCategory.RENT, date(2024, 6, 5)),
            # Transaction from different year (2023)
            _create_txn("old", Decimal("-5000.00"), TransactionCategory.RENT, date(2023, 12, 1)),
        ]
        calc = MetricsCalculator()
        yearly = calc.calculate_yearly_total(txs, 2024)

        assert yearly["total_income"] == Decimal("200000.00")
        assert yearly["total_expenses"] == Decimal("50000.00")
        assert yearly["net_cashflow"] == Decimal("150000.00")

    def test_calculate_all_convenience(self) -> None:
        """calculate_all: infers min/max dates, returns empty list on empty input."""
        calc = MetricsCalculator()
        assert calc.calculate_all([]) == []

        txs = [
            _create_txn("t1", Decimal("-1000.00"), TransactionCategory.DINING, date(2024, 1, 15)),
            _create_txn("t2", Decimal("-2000.00"), TransactionCategory.DINING, date(2024, 2, 10)),
        ]
        results = calc.calculate_all(txs)
        assert len(results) == 2
        assert [r.month for r in results] == [1, 2]

    def test_calculate_range_inverted_dates_raises_value_error(self) -> None:
        """calculate_range raises ValueError when start date is after end date."""
        calc = MetricsCalculator()
        with pytest.raises(ValueError, match=r"Start date .* cannot be after end date"):
            calc.calculate_range([], date(2024, 2, 1), date(2024, 1, 1))

    def test_all_transactions_excluded_month(self) -> None:
        """Month with only TRANSFER/SAVINGS yields 0 totals and 0 transaction count."""
        txs = [
            _create_txn("t1", Decimal("-10000.00"), TransactionCategory.TRANSFER, date(2024, 1, 5)),
            _create_txn("t2", Decimal("-20000.00"), TransactionCategory.SAVINGS, date(2024, 1, 10)),
        ]
        calc = MetricsCalculator()
        metrics = calc.calculate_monthly(txs, 2024, 1)

        assert metrics.total_income == Decimal("0.00")
        assert metrics.total_expenses == Decimal("0.00")
        assert metrics.net_cashflow == Decimal("0.00")
        assert metrics.transaction_count == 0
        assert metrics.by_category == []

    def test_custom_aggregation_config(self) -> None:
        """Custom AggregationConfig: custom excluded categories."""
        custom_config = AggregationConfig(
            excluded_categories=frozenset({TransactionCategory.RENT}),
            round_to=3,
        )
        calc = MetricsCalculator(config=custom_config)
        txs = [
            _create_txn("t1", Decimal("-50000.00"), TransactionCategory.RENT, date(2024, 1, 5)),
            _create_txn("t2", Decimal("-1000.00"), TransactionCategory.DINING, date(2024, 1, 10)),
        ]
        metrics = calc.calculate_monthly(txs, 2024, 1)

        # RENT was excluded, DINING retained
        assert metrics.total_expenses == Decimal("1000.00")
        assert len(metrics.by_category) == 1
        assert metrics.by_category[0].category == TransactionCategory.DINING
