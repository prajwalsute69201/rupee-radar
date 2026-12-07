"""Unit tests for annual projections, monthly scheduling, and category forecasts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.analytics.projections import (
    AnnualProjection,
    CategoryForecast,
    MonthlyForecast,
    ProjectionEngine,
)
from src.analytics.variance_classifier import VarianceProfile, VarianceType
from src.models.recurring import Frequency, RecurringTransaction
from src.models.transaction import TransactionCategory


def _create_recurring(
    merchant: str = "NETFLIX",
    amount: Decimal = Decimal("-649.00"),
    frequency: Frequency = Frequency.MONTHLY,
    category: TransactionCategory = TransactionCategory.ENTERTAINMENT,
    confidence: float = 0.90,
) -> RecurringTransaction:
    """Helper to create a valid RecurringTransaction."""
    return RecurringTransaction(
        id="rec_12345",
        merchant=merchant,
        category=category,
        amount=amount,
        frequency=frequency,
        start_date=date(2024, 1, 1),
        confidence=confidence,
        transaction_ids=["tx1", "tx2", "tx3"],
    )


def _create_profile(
    variance_type: VarianceType = VarianceType.FIXED,
    amount_mean: Decimal = Decimal("649.00"),
    amount_std: Decimal = Decimal("0.00"),
    amount_min: Decimal = Decimal("649.00"),
    amount_max: Decimal = Decimal("649.00"),
    confidence: float = 1.0,
) -> VarianceProfile:
    """Helper to create a valid VarianceProfile."""
    amount_range = (amount_min, amount_max) if variance_type == VarianceType.VARIABLE else None
    return VarianceProfile(
        variance_type=variance_type,
        amount_mean=amount_mean,
        amount_std=amount_std,
        amount_cv=0.0 if amount_mean == 0 else float(amount_std / amount_mean),
        amount_min=amount_min,
        amount_max=amount_max,
        amount_range=amount_range,
        confidence=confidence,
        sample_count=3,
    )


class TestProjectionModels:
    """Test model immutability, range properties, and flags."""

    def test_annual_projection_properties(self) -> None:
        fixed_proj = AnnualProjection(
            merchant="NETFLIX",
            category=TransactionCategory.ENTERTAINMENT,
            frequency=Frequency.MONTHLY,
            variance_type=VarianceType.FIXED,
            annualized_amount=Decimal("7788.00"),
            annualized_min=None,
            annualized_max=None,
            annualized_std=None,
            monthly_equivalent=Decimal("649.00"),
            confidence=0.90,
            transaction_ids=["tx1", "tx2"],
        )
        assert fixed_proj.is_variable is False
        assert fixed_proj.annualized_range is None

        var_proj = fixed_proj.model_copy(
            update={
                "variance_type": VarianceType.VARIABLE,
                "annualized_min": Decimal("6000.00"),
                "annualized_max": Decimal("9000.00"),
            }
        )
        assert var_proj.is_variable is True
        assert var_proj.annualized_range == (Decimal("6000.00"), Decimal("9000.00"))

    def test_models_are_frozen(self) -> None:
        proj = AnnualProjection(
            merchant="NETFLIX",
            category=TransactionCategory.ENTERTAINMENT,
            frequency=Frequency.MONTHLY,
            variance_type=VarianceType.FIXED,
            annualized_amount=Decimal("7788.00"),
            monthly_equivalent=Decimal("649.00"),
            confidence=0.90,
            transaction_ids=["tx1"],
        )
        with pytest.raises(ValidationError):
            proj.annualized_amount = Decimal("8000.00")  # type: ignore[misc]

        forecast = MonthlyForecast(
            year=2024,
            month=1,
            projected_total=Decimal("649.00"),
            projected_by_category={TransactionCategory.ENTERTAINMENT: Decimal("649.00")},
            projected_by_merchant={"NETFLIX": Decimal("649.00")},
            uncertain_merchants=[],
        )
        assert forecast.has_uncertainty is False
        with pytest.raises(ValidationError):
            forecast.month = 2  # type: ignore[misc]

        cat_f = CategoryForecast(
            category=TransactionCategory.ENTERTAINMENT,
            annualized_total=Decimal("7788.00"),
            annualized_min=Decimal("7788.00"),
            annualized_max=Decimal("7788.00"),
            recurring_count=1,
            percent_of_total=100.0,
        )
        with pytest.raises(ValidationError):
            cat_f.percent_of_total = 50.0  # type: ignore[misc]


class TestProjectionEngine:
    """Unit tests covering all projection scenarios, multipliers, rounding, and rollups."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match="months_ahead cannot be negative"):
            ProjectionEngine(months_ahead=-1)

    def test_monthly_fixed(self) -> None:
        """Monthly fixed: Netflix ₹649/month, FIXED -> annualized_amount=7788, monthly_equivalent=649.00."""
        rec = _create_recurring(amount=Decimal("-649.00"), frequency=Frequency.MONTHLY)
        prof = _create_profile(amount_mean=Decimal("649.00"))

        engine = ProjectionEngine()
        proj = engine.project_recurring(rec, prof)

        assert proj is not None
        assert proj.annualized_amount == Decimal("7788.00")
        assert proj.monthly_equivalent == Decimal("649.00")
        assert proj.annualized_min is None
        assert proj.annualized_max is None

    def test_quarterly_fixed(self) -> None:
        """Quarterly fixed: insurance ₹3000/quarter -> annualized_amount=12000."""
        rec = _create_recurring(
            merchant="LIC",
            amount=Decimal("-3000.00"),
            frequency=Frequency.QUARTERLY,
            category=TransactionCategory.SAVINGS,
        )
        prof = _create_profile(amount_mean=Decimal("3000.00"))

        engine = ProjectionEngine()
        proj = engine.project_recurring(rec, prof)

        assert proj is not None
        assert proj.annualized_amount == Decimal("12000.00")
        assert proj.monthly_equivalent == Decimal("1000.00")

    def test_weekly_fixed(self) -> None:
        """Weekly fixed: ₹100/week -> annualized_amount=5200."""
        rec = _create_recurring(
            merchant="MILK_SUB",
            amount=Decimal("-100.00"),
            frequency=Frequency.WEEKLY,
            category=TransactionCategory.GROCERIES,
        )
        prof = _create_profile(amount_mean=Decimal("100.00"))

        engine = ProjectionEngine()
        proj = engine.project_recurring(rec, prof)

        assert proj is not None
        assert proj.annualized_amount == Decimal("5200.00")
        assert proj.monthly_equivalent == Decimal("433.33")

    def test_yearly_fixed(self) -> None:
        """Yearly fixed: ₹5000/year -> annualized_amount=5000."""
        rec = _create_recurring(
            merchant="CLUB_MEMBERSHIP",
            amount=Decimal("-5000.00"),
            frequency=Frequency.YEARLY,
            category=TransactionCategory.ENTERTAINMENT,
        )
        prof = _create_profile(amount_mean=Decimal("5000.00"))

        engine = ProjectionEngine()
        proj = engine.project_recurring(rec, prof)

        assert proj is not None
        assert proj.annualized_amount == Decimal("5000.00")
        assert proj.monthly_equivalent == Decimal("416.67")

    def test_variable_monthly(self) -> None:
        """Variable monthly: electricity amounts [800, 1200] mean 1000 -> annualized_amount=12000, min=9600, max=14400."""
        rec = _create_recurring(
            merchant="TATA_POWER",
            amount=Decimal("-1000.00"),
            frequency=Frequency.MONTHLY,
            category=TransactionCategory.UTILITIES,
        )
        prof = _create_profile(
            variance_type=VarianceType.VARIABLE,
            amount_mean=Decimal("1000.00"),
            amount_std=Decimal("200.00"),
            amount_min=Decimal("800.00"),
            amount_max=Decimal("1200.00"),
        )

        engine = ProjectionEngine()
        proj = engine.project_recurring(rec, prof)

        assert proj is not None
        assert proj.annualized_amount == Decimal("12000.00")
        assert proj.annualized_min == Decimal("9600.00")
        assert proj.annualized_max == Decimal("14400.00")
        assert proj.annualized_std == Decimal("2400.00")
        assert proj.annualized_range == (Decimal("9600.00"), Decimal("14400.00"))

    def test_category_forecast(self) -> None:
        """Category forecast: two DINING recurring (₹649, ₹299/month) + one UTILITIES (₹1000/month) -> DINING 11376, UTILITIES 12000."""
        engine = ProjectionEngine()

        d1 = engine.project_recurring(
            _create_recurring(
                "SWIGGY_ONE", Decimal("-649.00"), category=TransactionCategory.DINING
            ),
            _create_profile(amount_mean=Decimal("649.00")),
        )
        d2 = engine.project_recurring(
            _create_recurring(
                "ZOMATO_GOLD", Decimal("-299.00"), category=TransactionCategory.DINING
            ),
            _create_profile(amount_mean=Decimal("299.00")),
        )
        u1 = engine.project_recurring(
            _create_recurring(
                "BESCOM", Decimal("-1000.00"), category=TransactionCategory.UTILITIES
            ),
            _create_profile(amount_mean=Decimal("1000.00")),
        )

        assert d1 is not None and d2 is not None and u1 is not None
        projections = [d1, d2, u1]

        category_forecasts = engine.forecast_by_category(projections)

        assert len(category_forecasts) == 2
        # Sorted by annualized_total descending: UTILITIES (12000) > DINING (11376)
        top = category_forecasts[0]
        assert top.category == TransactionCategory.UTILITIES
        assert top.annualized_total == Decimal("12000.00")
        assert pytest.approx(top.percent_of_total, abs=0.2) == 51.33

        second = category_forecasts[1]
        assert second.category == TransactionCategory.DINING
        assert second.annualized_total == Decimal("11376.00")
        assert second.recurring_count == 2
        assert pytest.approx(second.percent_of_total, abs=0.2) == 48.67

    def test_monthly_forecast_rollover(self) -> None:
        """Monthly forecast rollover: start=date(2024, 11, 1), months_ahead=3 -> months 11, 12, 1 (year 2025)."""
        engine = ProjectionEngine(months_ahead=3)
        proj = engine.project_recurring(
            _create_recurring(amount=Decimal("-649.00")),
            _create_profile(amount_mean=Decimal("649.00")),
        )
        assert proj is not None

        forecasts = engine.forecast_monthly([proj], start=date(2024, 11, 1))

        assert len(forecasts) == 3
        assert (forecasts[0].year, forecasts[0].month) == (2024, 11)
        assert (forecasts[1].year, forecasts[1].month) == (2024, 12)
        assert (forecasts[2].year, forecasts[2].month) == (2025, 1)

    def test_quarterly_scheduling(self) -> None:
        """Quarterly scheduling: quarterly projection only appears in months where (month - start_month) % 3 == 0."""
        engine = ProjectionEngine(months_ahead=6)
        proj = engine.project_recurring(
            _create_recurring(
                merchant="HDFC_LIFE",
                amount=Decimal("-3000.00"),
                frequency=Frequency.QUARTERLY,
                category=TransactionCategory.SAVINGS,
            ),
            _create_profile(amount_mean=Decimal("3000.00")),
        )
        assert proj is not None

        start = date(2024, 1, 1)
        forecasts = engine.forecast_monthly([proj], start=start)

        # Expected to bill in months 0 (Jan) and 3 (Apr)
        assert forecasts[0].projected_total == Decimal("3000.00")  # Jan (month 1, offset 0)
        assert forecasts[1].projected_total == Decimal("0.00")  # Feb
        assert forecasts[2].projected_total == Decimal("0.00")  # Mar
        assert forecasts[3].projected_total == Decimal("3000.00")  # Apr (month 4, offset 3)
        assert forecasts[4].projected_total == Decimal("0.00")  # May
        assert forecasts[5].projected_total == Decimal("0.00")  # Jun

    def test_uncertain_merchants_flagged(self) -> None:
        engine = ProjectionEngine(months_ahead=1)
        proj = engine.project_recurring(
            _create_recurring(
                merchant="TATA_POWER",
                amount=Decimal("-1000.00"),
                category=TransactionCategory.UTILITIES,
            ),
            _create_profile(variance_type=VarianceType.VARIABLE, amount_mean=Decimal("1000.00")),
        )
        assert proj is not None

        forecasts = engine.forecast_monthly([proj], start=date(2024, 1, 1))
        assert len(forecasts) == 1
        assert forecasts[0].has_uncertainty is True
        assert "TATA_POWER" in forecasts[0].uncertain_merchants

    def test_empty_inputs(self) -> None:
        engine = ProjectionEngine()
        assert engine.forecast_by_category([]) == []
        assert engine.forecast_monthly([], start=date(2024, 1, 1)) == []

        empty_ahead_engine = ProjectionEngine(months_ahead=0)
        proj = engine.project_recurring(_create_recurring(), _create_profile())
        assert proj is not None
        assert empty_ahead_engine.forecast_monthly([proj], start=date(2024, 1, 1)) == []

    def test_zero_amount_skipped(self) -> None:
        engine = ProjectionEngine()
        rec_zero = _create_recurring(amount=Decimal("0.00"))
        prof = _create_profile(amount_mean=Decimal("0.00"))

        assert engine.project_recurring(rec_zero, prof) is None

    def test_decimal_rounding_precision(self) -> None:
        """Assert Decimal('0.01') quantization with no float representation artifacts."""
        engine = ProjectionEngine()
        # ₹649.333333... monthly equivalent check
        rec = _create_recurring(amount=Decimal("-649.00"), frequency=Frequency.MONTHLY)
        prof = _create_profile(amount_mean=Decimal("649.00"))
        proj = engine.project_recurring(rec, prof)

        assert proj is not None
        assert proj.annualized_amount.as_tuple().exponent == -2
        assert proj.monthly_equivalent.as_tuple().exponent == -2
        assert str(proj.monthly_equivalent) == "649.00"

    def test_project_all_wrapper(self) -> None:
        engine = ProjectionEngine(months_ahead=3)
        rec = _create_recurring(amount=Decimal("-649.00"))
        prof = _create_profile(amount_mean=Decimal("649.00"))

        projections, monthly, category_rollups = engine.project_all(
            [(rec, prof)], start=date(2024, 1, 1)
        )

        assert len(projections) == 1
        assert len(monthly) == 3
        assert len(category_rollups) == 1
        assert category_rollups[0].percent_of_total == 100.0
