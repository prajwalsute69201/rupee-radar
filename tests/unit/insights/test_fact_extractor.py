"""Unit tests for the quantitative fact manifest builder (FactExtractor)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from src.analytics.projections import AnnualProjection
from src.analytics.rankings import RankingsEngine
from src.insights.fact_extractor import FactExtractor
from src.models.metrics import CategoryBreakdown, MonthlyMetrics
from src.models.recurring import Frequency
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


def _create_monthly_metrics(
    year: int,
    month: int,
    total_income: Decimal,
    total_expenses: Decimal,
    by_category: list[CategoryBreakdown] | None = None,
    transaction_count: int = 5,
) -> MonthlyMetrics:
    """Helper to construct valid MonthlyMetrics instances."""
    return MonthlyMetrics(
        year=year,
        month=month,
        total_income=total_income,
        total_expenses=total_expenses,
        net_cashflow=total_income - total_expenses,
        by_category=by_category or [],
        transaction_count=transaction_count,
    )


def _create_projection(
    annualized_amount: Decimal,
    merchant: str = "NETFLIX",
    category: TransactionCategory = TransactionCategory.ENTERTAINMENT,
) -> AnnualProjection:
    """Helper to construct valid AnnualProjection instances."""
    return AnnualProjection(
        merchant=merchant,
        category=category,
        frequency=Frequency.MONTHLY,
        variance_type="FIXED",
        annualized_amount=annualized_amount,
        annualized_min=annualized_amount,
        annualized_max=annualized_amount,
        annualized_std=Decimal("0.00"),
        monthly_equivalent=annualized_amount / Decimal("12"),
        confidence=0.95,
        transaction_ids=["tx1", "tx2"],
    )


class TestFactExtractor:
    """Test suite covering FactExtractor manifest generation, data quality flags, and serialization."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match=r"top_categories must be >= 1"):
            FactExtractor(top_categories=0)
        with pytest.raises(ValueError, match=r"top_merchants must be >= 1"):
            FactExtractor(top_merchants=0)
        with pytest.raises(ValueError, match=r"top_movers must be >= 1"):
            FactExtractor(top_movers=0)

    def test_basic_manifest(self) -> None:
        """Basic manifest with 2 months of metrics, known totals, categories, and merchants."""
        m1 = _create_monthly_metrics(2024, 1, Decimal("60000.00"), Decimal("20000.00"))
        m2 = _create_monthly_metrics(2024, 2, Decimal("60000.00"), Decimal("30000.00"))
        monthly = [m1, m2]

        txs = [
            _create_txn(
                "t1", Decimal("-15000.00"), TransactionCategory.DINING, "Swiggy", date(2024, 1, 10)
            ),
            _create_txn(
                "t2",
                Decimal("-5000.00"),
                TransactionCategory.GROCERIES,
                "Blinkit",
                date(2024, 1, 20),
            ),
            _create_txn(
                "t3", Decimal("-30000.00"), TransactionCategory.RENT, "Landlord", date(2024, 2, 5)
            ),
        ]
        projections = [_create_projection(Decimal("12000.00"))]

        extractor = FactExtractor()
        engine = RankingsEngine()
        manifest = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=projections,
        )

        assert manifest.months_covered == 2
        assert manifest.period_start == date(2024, 1, 1)
        assert manifest.period_end == date(2024, 2, 29)
        assert manifest.total_income == Decimal("120000.00")
        assert manifest.total_expenses == Decimal("50000.00")
        assert manifest.net_cashflow == Decimal("70000.00")
        assert manifest.avg_monthly_income == Decimal("60000.00")
        assert manifest.avg_monthly_expenses == Decimal("25000.00")
        assert manifest.recurring_count == 1
        assert manifest.recurring_annualized_total == Decimal("12000.00")
        assert manifest.is_usable is True

    def test_top_n_truncation(self) -> None:
        """Top N truncation: 4 distinct categories, top_categories=2 -> len(top_categories) == 2."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("10000.00"), Decimal("4000.00"))]
        txs = [
            _create_txn("t1", Decimal("-1000.00"), TransactionCategory.DINING, "M1"),
            _create_txn("t2", Decimal("-1000.00"), TransactionCategory.GROCERIES, "M2"),
            _create_txn("t3", Decimal("-1000.00"), TransactionCategory.SHOPPING, "M3"),
            _create_txn("t4", Decimal("-1000.00"), TransactionCategory.ENTERTAINMENT, "M4"),
        ]
        extractor = FactExtractor(top_categories=2, top_merchants=2)
        engine = RankingsEngine()
        manifest = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
        )

        assert len(manifest.top_categories) == 2
        assert len(manifest.top_merchants) == 2
        # Truncated categories cannot sum to 100%
        assert manifest.category_percentages_sum_to_100 is False

    def test_category_percentages_sum_to_100_flag(self) -> None:
        """category_percentages_sum_to_100 is True when all categories are captured."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("10000.00"), Decimal("2000.00"))]
        txs = [
            _create_txn("t1", Decimal("-1000.00"), TransactionCategory.DINING, "M1"),
            _create_txn("t2", Decimal("-1000.00"), TransactionCategory.GROCERIES, "M2"),
        ]
        extractor = FactExtractor(top_categories=5)
        engine = RankingsEngine()
        manifest = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
        )

        assert len(manifest.top_categories) == 2
        assert manifest.category_percentages_sum_to_100 is True

    def test_unknown_merchant_percentage(self) -> None:
        """Unknown merchant percentage: 2000 unknown out of 10000 total -> 20.0%, has_unknown_merchants=True."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("0.00"), Decimal("10000.00"))]
        txs = [
            _create_txn("t1", Decimal("-2000.00"), TransactionCategory.SHOPPING, merchant=None),
            _create_txn("t2", Decimal("-8000.00"), TransactionCategory.SHOPPING, merchant="Amazon"),
        ]
        extractor = FactExtractor()
        engine = RankingsEngine()
        manifest = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
        )

        assert manifest.unknown_merchant_percentage == 20.0
        assert manifest.has_unknown_merchants is True

    def test_empty_monthly_raises_value_error(self) -> None:
        """Empty monthly list raises ValueError."""
        extractor = FactExtractor()
        engine = RankingsEngine()
        with pytest.raises(ValueError, match="Cannot build manifest from empty monthly metrics"):
            extractor.extract(
                monthly=[],
                rankings=engine,
                transactions=[_create_txn("t1", Decimal("-100.00"))],
                recurring_projections=[],
            )

    def test_empty_transactions_raises_value_error(self) -> None:
        """Empty transactions list with non-empty monthly metrics raises ValueError."""
        extractor = FactExtractor()
        engine = RankingsEngine()
        monthly = [_create_monthly_metrics(2024, 1, Decimal("1000.00"), Decimal("500.00"))]
        with pytest.raises(
            ValueError, match="Cannot build manifest with non-empty monthly metrics"
        ):
            extractor.extract(
                monthly=monthly,
                rankings=engine,
                transactions=[],
                recurring_projections=[],
            )

    def test_hhi_interpretation(self) -> None:
        """HHI concentration interpretation: < 1500 competitive, 1500-2500 moderate, >= 2500 concentrated."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("0.00"), Decimal("1000.00"))]
        extractor = FactExtractor()
        engine = RankingsEngine()

        # 1 single merchant -> HHI 10000 -> concentrated
        txs_single = [_create_txn("t1", Decimal("-1000.00"), merchant="AMAZON")]
        m_conc = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs_single,
            recurring_projections=[],
        )
        assert m_conc.merchant_hhi == 10000.0
        assert m_conc.hhi_interpretation == "concentrated"

        # 4 equal merchants -> HHI 2500 -> concentrated
        txs_4 = [
            _create_txn("t1", Decimal("-250.00"), merchant="M1"),
            _create_txn("t2", Decimal("-250.00"), merchant="M2"),
            _create_txn("t3", Decimal("-250.00"), merchant="M3"),
            _create_txn("t4", Decimal("-250.00"), merchant="M4"),
        ]
        m_4 = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs_4,
            recurring_projections=[],
        )
        assert m_4.merchant_hhi == 2500.0
        assert m_4.hhi_interpretation == "concentrated"

        # 10 equal merchants -> HHI 1000 -> competitive
        txs_10 = [_create_txn(f"t{i}", Decimal("-100.00"), merchant=f"M{i}") for i in range(10)]
        m_comp = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs_10,
            recurring_projections=[],
        )
        assert m_comp.merchant_hhi == 1000.0
        assert m_comp.hhi_interpretation == "competitive"

    def test_recurring_share(self) -> None:
        """Recurring share: 12,000 annualized recurring, 6,000 total expenses over 1 month -> 16.67% share."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("0.00"), Decimal("6000.00"))]
        txs = [_create_txn("t1", Decimal("-6000.00"), TransactionCategory.DINING, "Restaurant")]
        projections = [
            _create_projection(Decimal("6000.00"), merchant="Netflix"),
            _create_projection(Decimal("6000.00"), merchant="Gym"),
        ]
        extractor = FactExtractor()
        engine = RankingsEngine()
        manifest = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=projections,
        )

        assert manifest.recurring_count == 2
        assert manifest.recurring_annualized_total == Decimal("12000.00")
        # 6000 * 12 / 1 = 72,000 annualized expenses. 12000 / 72000 * 100 = 16.67%
        assert manifest.recurring_share_of_expenses == 16.67

    def test_to_prompt_dict_serialization(self) -> None:
        """to_prompt_dict serializes Decimal to string, dates to ISO strings, and json.dumps() succeeds."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("50000.00"), Decimal("20000.00"))]
        txs = [_create_txn("t1", Decimal("-20000.00"), TransactionCategory.SHOPPING, "Store")]
        extractor = FactExtractor()
        engine = RankingsEngine()
        manifest = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
        )

        prompt_dict = extractor.to_prompt_dict(manifest)
        assert isinstance(prompt_dict["total_income"], str)
        assert isinstance(prompt_dict["period_start"], str)
        assert prompt_dict["period_start"] == "2024-01-01"

        # json.dumps must succeed without any TypeError
        dumped = json.dumps(prompt_dict)
        assert '"total_income": "50000.00"' in dumped

    def test_is_usable(self) -> None:
        """is_usable is True when total_expenses > 0 and months_covered >= 1; False when expenses == 0."""
        monthly_zero = [_create_monthly_metrics(2024, 1, Decimal("1000.00"), Decimal("0.00"))]
        txs_income = [_create_txn("t1", Decimal("1000.00"), TransactionCategory.INCOME)]
        extractor = FactExtractor()
        engine = RankingsEngine()
        manifest_zero = extractor.extract(
            monthly=monthly_zero,
            rankings=engine,
            transactions=txs_income,
            recurring_projections=[],
        )
        assert manifest_zero.is_usable is False

        monthly_valid = [_create_monthly_metrics(2024, 1, Decimal("1000.00"), Decimal("500.00"))]
        txs_exp = [_create_txn("t1", Decimal("-500.00"), TransactionCategory.DINING)]
        manifest_valid = extractor.extract(
            monthly=monthly_valid,
            rankings=engine,
            transactions=txs_exp,
            recurring_projections=[],
        )
        assert manifest_valid.is_usable is True

    def test_partial_month_flag(self) -> None:
        """has_partial_months is True when period_start.day != 1 or period_end is not last day."""
        monthly = [_create_monthly_metrics(2024, 1, Decimal("0.00"), Decimal("1000.00"))]
        txs = [_create_txn("t1", Decimal("-1000.00"))]
        extractor = FactExtractor()
        engine = RankingsEngine()

        # Start mid-month
        m1 = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
            period_start=date(2024, 1, 15),
        )
        assert m1.has_partial_months is True

        # End mid-month
        m2 = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
            period_end=date(2024, 1, 20),
        )
        assert m2.has_partial_months is True

        # Full month
        m3 = extractor.extract(
            monthly=monthly,
            rankings=engine,
            transactions=txs,
            recurring_projections=[],
        )
        assert m3.has_partial_months is False
