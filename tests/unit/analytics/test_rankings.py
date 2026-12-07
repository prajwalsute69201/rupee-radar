"""Unit tests for the rankings, movers, and distributions layer (RankingsEngine)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from src.analytics.rankings import (
    MerchantRanking,
    RankingsEngine,
)
from src.models.metrics import CategoryBreakdown, MonthlyMetrics
from src.models.transaction import Transaction, TransactionCategory


def _create_txn(
    txn_id: str,
    amount: Decimal,
    category: TransactionCategory = TransactionCategory.SHOPPING,
    merchant: str | None = None,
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
        merchant=merchant,
    )


class TestRankingsModels:
    """Validate model properties and immutability."""

    def test_merchant_ranking_is_top_3(self) -> None:
        r1 = MerchantRanking(
            merchant="AMAZON",
            category=TransactionCategory.SHOPPING,
            total_amount=Decimal("5000.00"),
            transaction_count=2,
            percentage_of_total=50.0,
            rank=1,
        )
        assert r1.is_top_3 is True

        r3 = r1.model_copy(update={"rank": 3})
        assert r3.is_top_3 is True

        r4 = r1.model_copy(update={"rank": 4})
        assert r4.is_top_3 is False


class TestRankingsEngine:
    """Test suite for RankingsEngine methods and domain edge cases."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match=r"top_n must be >= 1"):
            RankingsEngine(top_n=0)
        with pytest.raises(ValueError, match=r"min_transactions_for_merchant must be >= 1"):
            RankingsEngine(min_transactions_for_merchant=0)

    def test_merchant_ranking_basic(self) -> None:
        """Merchant ranking: 3 Swiggy (1000 total), 2 Amazon (5000 total), 1 Uber (200) -> Amazon, Swiggy, Uber; sum 100.00."""
        txs = [
            # 2 Amazon: 3000 + 2000 = 5000
            _create_txn("a1", Decimal("-3000.00"), TransactionCategory.SHOPPING, "Amazon"),
            _create_txn("a2", Decimal("-2000.00"), TransactionCategory.SHOPPING, "Amazon"),
            # 3 Swiggy: 300 + 300 + 400 = 1000
            _create_txn("s1", Decimal("-300.00"), TransactionCategory.DINING, "Swiggy"),
            _create_txn("s2", Decimal("-300.00"), TransactionCategory.DINING, "Swiggy"),
            _create_txn("s3", Decimal("-400.00"), TransactionCategory.DINING, "Swiggy"),
            # 1 Uber: 200
            _create_txn("u1", Decimal("-200.00"), TransactionCategory.TRANSPORT, "Uber"),
        ]
        engine = RankingsEngine()
        ranks = engine.rank_merchants(txs)

        assert len(ranks) == 3
        assert [r.merchant for r in ranks] == ["Amazon", "Swiggy", "Uber"]
        assert [r.rank for r in ranks] == [1, 2, 3]
        assert [r.total_amount for r in ranks] == [
            Decimal("5000.00"),
            Decimal("1000.00"),
            Decimal("200.00"),
        ]
        assert [r.transaction_count for r in ranks] == [2, 3, 1]
        assert round(sum(r.percentage_of_total for r in ranks), 2) == 100.00
        assert ranks[0].is_top_3 is True
        assert ranks[1].is_top_3 is True
        assert ranks[2].is_top_3 is True

    def test_merchant_none_grouped_under_unknown(self) -> None:
        """Unlabeled merchants (merchant=None) are grouped under 'Unknown'."""
        txs = [
            _create_txn("u1", Decimal("-1500.00"), TransactionCategory.DINING, merchant=None),
            _create_txn("u2", Decimal("-500.00"), TransactionCategory.DINING, merchant=""),
            _create_txn("k1", Decimal("-1000.00"), TransactionCategory.DINING, merchant="KFC"),
        ]
        engine = RankingsEngine()
        ranks = engine.rank_merchants(txs)

        assert len(ranks) == 2
        # Unknown total is 2000, KFC is 1000
        assert ranks[0].merchant == "Unknown"
        assert ranks[0].total_amount == Decimal("2000.00")
        assert ranks[0].transaction_count == 2
        assert ranks[1].merchant == "KFC"
        assert ranks[1].total_amount == Decimal("1000.00")

    def test_min_transactions_for_merchant(self) -> None:
        """min_transactions_for_merchant=2 filters out single transactions without ranking gaps."""
        txs = [
            _create_txn("a1", Decimal("-3000.00"), TransactionCategory.SHOPPING, "Amazon"),
            _create_txn("a2", Decimal("-2000.00"), TransactionCategory.SHOPPING, "Amazon"),
            _create_txn("s1", Decimal("-500.00"), TransactionCategory.DINING, "Swiggy"),
            _create_txn("s2", Decimal("-500.00"), TransactionCategory.DINING, "Swiggy"),
            _create_txn(
                "u1", Decimal("-10000.00"), TransactionCategory.TRANSPORT, "OneTimePurchase"
            ),
        ]
        engine = RankingsEngine(min_transactions_for_merchant=2)
        ranks = engine.rank_merchants(txs)

        # OneTimePurchase had 1 tx so it was filtered out
        assert len(ranks) == 2
        assert [r.merchant for r in ranks] == ["Amazon", "Swiggy"]
        assert [r.rank for r in ranks] == [1, 2]
        assert round(sum(r.percentage_of_total for r in ranks), 2) == 100.00

    def test_category_ranking(self) -> None:
        """Category ranking verifies merchant_count per category and sorts descending by total."""
        txs = [
            _create_txn("d1", Decimal("-500.00"), TransactionCategory.DINING, "Swiggy"),
            _create_txn("d2", Decimal("-700.00"), TransactionCategory.DINING, "Zomato"),
            _create_txn("s1", Decimal("-5000.00"), TransactionCategory.SHOPPING, "Amazon"),
            _create_txn("s2", Decimal("-2000.00"), TransactionCategory.SHOPPING, "Amazon"),
        ]
        engine = RankingsEngine()
        ranks = engine.rank_categories(txs)

        assert len(ranks) == 2
        assert ranks[0].category == TransactionCategory.SHOPPING
        assert ranks[0].total_amount == Decimal("7000.00")
        assert ranks[0].transaction_count == 2
        assert ranks[0].merchant_count == 1  # only Amazon

        assert ranks[1].category == TransactionCategory.DINING
        assert ranks[1].total_amount == Decimal("1200.00")
        assert ranks[1].transaction_count == 2
        assert ranks[1].merchant_count == 2  # Swiggy and Zomato

        assert round(sum(r.percentage_of_total for r in ranks), 2) == 100.00

    def test_empty_input(self) -> None:
        """Empty input returns empty lists, zero stats, and 0.0 HHI."""
        engine = RankingsEngine()
        assert engine.rank_merchants([]) == []
        assert engine.rank_categories([]) == []
        assert engine.month_over_month([]) == []

        dist = engine.distribution([])
        assert dist.count == 0
        assert dist.mean == Decimal("0.00")
        assert dist.total == Decimal("0.00")

        assert engine.concentration_hhi([]) == 0.0

    def test_excluded_transactions(self) -> None:
        """TRANSFER, SAVINGS, and positive income transactions are excluded from rankings and distributions."""
        txs = [
            _create_txn("t1", Decimal("-10000.00"), TransactionCategory.TRANSFER, "BankTransfer"),
            _create_txn("s1", Decimal("-20000.00"), TransactionCategory.SAVINGS, "FixedDeposit"),
            _create_txn("inc", Decimal("50000.00"), TransactionCategory.INCOME, "Employer"),
            _create_txn("zero", Decimal("0.00"), TransactionCategory.OTHER, "ZeroTx"),
        ]
        engine = RankingsEngine()
        assert engine.rank_merchants(txs) == []
        assert engine.rank_categories(txs) == []
        assert engine.distribution(txs).count == 0
        assert engine.concentration_hhi(txs) == 0.0

    def test_mom_up(self) -> None:
        """MoM up: Jan DINING 1000, Feb 1500 -> absolute_change=500, percentage_change=50.0, direction='up'."""
        jan = MonthlyMetrics(
            year=2024,
            month=1,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("1000.00"),
            net_cashflow=Decimal("-1000.00"),
            by_category=[
                CategoryBreakdown(
                    category=TransactionCategory.DINING,
                    total=Decimal("1000.00"),
                    count=2,
                    percentage=100.0,
                )
            ],
            transaction_count=2,
        )
        feb = MonthlyMetrics(
            year=2024,
            month=2,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("1500.00"),
            net_cashflow=Decimal("-1500.00"),
            by_category=[
                CategoryBreakdown(
                    category=TransactionCategory.DINING,
                    total=Decimal("1500.00"),
                    count=3,
                    percentage=100.0,
                )
            ],
            transaction_count=3,
        )
        engine = RankingsEngine()
        movers = engine.month_over_month([jan, feb])

        assert len(movers) == 1
        m = movers[0]
        assert m.category == TransactionCategory.DINING
        assert m.current_year == 2024
        assert m.current_month == 2
        assert m.previous_month_total == Decimal("1000.00")
        assert m.current_month_total == Decimal("1500.00")
        assert m.absolute_change == Decimal("500.00")
        assert m.percentage_change == 50.0
        assert m.direction == "up"

    def test_mom_down(self) -> None:
        """MoM down: Feb DINING 1000, Mar 800 -> absolute_change=-200, percentage_change=-20.0, direction='down'."""
        m1 = MonthlyMetrics(
            year=2024,
            month=2,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("1000.00"),
            net_cashflow=Decimal("-1000.00"),
            by_category=[
                CategoryBreakdown(
                    category=TransactionCategory.DINING,
                    total=Decimal("1000.00"),
                    count=2,
                    percentage=100.0,
                )
            ],
            transaction_count=2,
        )
        m2 = MonthlyMetrics(
            year=2024,
            month=3,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("800.00"),
            net_cashflow=Decimal("-800.00"),
            by_category=[
                CategoryBreakdown(
                    category=TransactionCategory.DINING,
                    total=Decimal("800.00"),
                    count=1,
                    percentage=100.0,
                )
            ],
            transaction_count=1,
        )
        engine = RankingsEngine()
        movers = engine.month_over_month([m1, m2])

        assert len(movers) == 1
        m = movers[0]
        assert m.absolute_change == Decimal("-200.00")
        assert m.percentage_change == -20.0
        assert m.direction == "down"

    def test_mom_zero_previous(self) -> None:
        """MoM zero previous: Jan no DINING, Feb 500 -> previous_total=0, percentage_change=None, direction='up'."""
        jan = MonthlyMetrics(
            year=2024,
            month=1,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("1000.00"),
            net_cashflow=Decimal("-1000.00"),
            by_category=[
                CategoryBreakdown(
                    category=TransactionCategory.GROCERIES,
                    total=Decimal("1000.00"),
                    count=1,
                    percentage=100.0,
                )
            ],
            transaction_count=1,
        )
        feb = MonthlyMetrics(
            year=2024,
            month=2,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("1500.00"),
            net_cashflow=Decimal("-1500.00"),
            by_category=[
                CategoryBreakdown(
                    category=TransactionCategory.GROCERIES,
                    total=Decimal("1000.00"),
                    count=1,
                    percentage=66.67,
                ),
                CategoryBreakdown(
                    category=TransactionCategory.DINING,
                    total=Decimal("500.00"),
                    count=1,
                    percentage=33.33,
                ),
            ],
            transaction_count=2,
        )
        engine = RankingsEngine()
        movers = engine.month_over_month([jan, feb])

        # GROCERIES had change = 0 (direction="flat"), DINING had change = 500
        dining_mover = next(m for m in movers if m.category == TransactionCategory.DINING)
        assert dining_mover.previous_month_total == Decimal("0.00")
        assert dining_mover.current_month_total == Decimal("500.00")
        assert dining_mover.absolute_change == Decimal("500.00")
        assert dining_mover.percentage_change is None
        assert dining_mover.direction == "up"

    def test_mom_single_month(self) -> None:
        """MoM with a single month returns empty list."""
        jan = MonthlyMetrics(
            year=2024,
            month=1,
            total_income=Decimal("0.00"),
            total_expenses=Decimal("0.00"),
            net_cashflow=Decimal("0.00"),
            transaction_count=0,
        )
        engine = RankingsEngine()
        assert engine.month_over_month([jan]) == []

    def test_distribution_basic(self) -> None:
        """Distribution basic: amounts [100, 200, 300, 400] -> mean=250, median=250, min=100, max=400."""
        txs = [
            _create_txn("t1", Decimal("-100.00")),
            _create_txn("t2", Decimal("-200.00")),
            _create_txn("t3", Decimal("-300.00")),
            _create_txn("t4", Decimal("-400.00")),
        ]
        engine = RankingsEngine()
        dist = engine.distribution(txs)

        assert dist.count == 4
        assert dist.mean == Decimal("250.00")
        assert dist.median == Decimal("250.00")
        assert dist.min == Decimal("100.00")
        assert dist.max == Decimal("400.00")
        assert dist.total == Decimal("1000.00")

    def test_distribution_percentiles_interpolation(self) -> None:
        """Distribution percentiles: [10, 20, 30, 40] -> p50=25, p90=37, p95=38.5, p99=39.7."""
        txs = [
            _create_txn("t1", Decimal("-10.00")),
            _create_txn("t2", Decimal("-20.00")),
            _create_txn("t3", Decimal("-30.00")),
            _create_txn("t4", Decimal("-40.00")),
        ]
        engine = RankingsEngine()
        dist = engine.distribution(txs)

        assert dist.p50 == Decimal("25.00")
        assert dist.p90 == Decimal("37.00")
        assert dist.p95 == Decimal("38.50")
        assert dist.p99 == Decimal("39.70")

    def test_distribution_single_value(self) -> None:
        """Single value distribution: [500] -> all stats=500, std=0."""
        txs = [_create_txn("t1", Decimal("-500.00"))]
        engine = RankingsEngine()
        dist = engine.distribution(txs)

        assert dist.count == 1
        assert dist.mean == Decimal("500.00")
        assert dist.median == Decimal("500.00")
        assert dist.p50 == Decimal("500.00")
        assert dist.p90 == Decimal("500.00")
        assert dist.p95 == Decimal("500.00")
        assert dist.p99 == Decimal("500.00")
        assert dist.min == Decimal("500.00")
        assert dist.max == Decimal("500.00")
        assert dist.total == Decimal("500.00")
        assert dist.std == Decimal("0.00")

    def test_hhi_single_merchant(self) -> None:
        """HHI with single merchant: HHI=10000.0."""
        txs = [_create_txn("t1", Decimal("-500.00"), merchant="AMAZON")]
        engine = RankingsEngine()
        assert engine.concentration_hhi(txs) == 10000.0

    def test_hhi_equal_4_merchants(self) -> None:
        """HHI with 4 equal merchants: HHI=2500.0."""
        txs = [
            _create_txn("t1", Decimal("-250.00"), merchant="M1"),
            _create_txn("t2", Decimal("-250.00"), merchant="M2"),
            _create_txn("t3", Decimal("-250.00"), merchant="M3"),
            _create_txn("t4", Decimal("-250.00"), merchant="M4"),
        ]
        engine = RankingsEngine()
        assert engine.concentration_hhi(txs) == 2500.0

    def test_rounding_adjustment_exact_100(self) -> None:
        """Percentages sum to exactly 100.00 after residual adjustment."""
        # 3 merchants with equal amounts
        txs = [
            _create_txn("t1", Decimal("-100.00"), merchant="M1"),
            _create_txn("t2", Decimal("-100.00"), merchant="M2"),
            _create_txn("t3", Decimal("-100.00"), merchant="M3"),
        ]
        engine = RankingsEngine()
        ranks = engine.rank_merchants(txs)

        assert len(ranks) == 3
        # 33.34, 33.33, 33.33 -> sum 100.00
        assert round(sum(r.percentage_of_total for r in ranks), 2) == 100.00
