"""Unit tests for CategoryBreakdown and MonthlyMetrics models."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.metrics import CategoryBreakdown, MonthlyMetrics
from src.models.transaction import TransactionCategory


def test_category_breakdown_valid() -> None:
    """Verify valid CategoryBreakdown creation and properties."""
    breakdown = CategoryBreakdown(
        category=TransactionCategory.GROCERIES,
        total=Decimal("12500.50"),
        count=14,
        percentage=27.5,
    )
    assert breakdown.category == TransactionCategory.GROCERIES
    assert breakdown.total == Decimal("12500.50")
    assert breakdown.count == 14
    assert breakdown.percentage == 27.5


def test_category_breakdown_bounds() -> None:
    """Verify bounds validation for percentage and count."""
    # Negative count rejected
    with pytest.raises(ValidationError):
        CategoryBreakdown(
            category=TransactionCategory.DINING,
            total=Decimal("100.00"),
            count=-1,
            percentage=5.0,
        )

    # Percentage < 0 rejected
    with pytest.raises(ValidationError):
        CategoryBreakdown(
            category=TransactionCategory.DINING,
            total=Decimal("100.00"),
            count=1,
            percentage=-0.1,
        )

    # Percentage > 100 rejected
    with pytest.raises(ValidationError):
        CategoryBreakdown(
            category=TransactionCategory.DINING,
            total=Decimal("100.00"),
            count=1,
            percentage=100.1,
        )


def test_category_breakdown_frozen() -> None:
    """Verify CategoryBreakdown is immutable."""
    bd = CategoryBreakdown(
        category=TransactionCategory.RENT,
        total=Decimal("25000.00"),
        count=1,
        percentage=50.0,
    )
    with pytest.raises(ValidationError):
        bd.total = Decimal("30000.00")


def test_monthly_metrics_valid() -> None:
    """Verify MonthlyMetrics creation with net_cashflow matching total_income - total_expenses."""
    bd = CategoryBreakdown(
        category=TransactionCategory.DINING,
        total=Decimal("15000.00"),
        count=10,
        percentage=30.0,
    )
    metrics = MonthlyMetrics(
        year=2024,
        month=1,
        total_income=Decimal("85000.00"),
        total_expenses=Decimal("50000.00"),
        net_cashflow=Decimal("35000.00"),
        by_category=[bd],
        transaction_count=25,
    )
    assert metrics.year == 2024
    assert metrics.month == 1
    assert metrics.total_income == Decimal("85000.00")
    assert metrics.total_expenses == Decimal("50000.00")
    assert metrics.net_cashflow == Decimal("35000.00")
    assert len(metrics.by_category) == 1
    assert metrics.transaction_count == 25


def test_monthly_metrics_net_cashflow_mismatch_fails() -> None:
    """Verify net_cashflow validation fails if it differs from income - expenses."""
    with pytest.raises(ValidationError, match="does not match"):
        MonthlyMetrics(
            year=2024,
            month=1,
            total_income=Decimal("100000.00"),
            total_expenses=Decimal("40000.00"),
            net_cashflow=Decimal("50000.00"),  # Expected 60000.00
            transaction_count=10,
        )


def test_monthly_metrics_month_range() -> None:
    """Verify month must be strictly between 1 and 12."""
    # Month 0 rejected
    with pytest.raises(ValidationError):
        MonthlyMetrics(
            year=2024,
            month=0,
            total_income=Decimal("1000.00"),
            total_expenses=Decimal("500.00"),
            net_cashflow=Decimal("500.00"),
            transaction_count=2,
        )

    # Month 13 rejected
    with pytest.raises(ValidationError):
        MonthlyMetrics(
            year=2024,
            month=13,
            total_income=Decimal("1000.00"),
            total_expenses=Decimal("500.00"),
            net_cashflow=Decimal("500.00"),
            transaction_count=2,
        )


def test_monthly_metrics_year_range() -> None:
    """Verify year must be between 1900 and 2100."""
    with pytest.raises(ValidationError):
        MonthlyMetrics(
            year=1899,
            month=1,
            total_income=Decimal("1000.00"),
            total_expenses=Decimal("500.00"),
            net_cashflow=Decimal("500.00"),
            transaction_count=2,
        )

    with pytest.raises(ValidationError):
        MonthlyMetrics(
            year=2101,
            month=1,
            total_income=Decimal("1000.00"),
            total_expenses=Decimal("500.00"),
            net_cashflow=Decimal("500.00"),
            transaction_count=2,
        )


def test_monthly_metrics_frozen() -> None:
    """Verify MonthlyMetrics is immutable."""
    metrics = MonthlyMetrics(
        year=2024,
        month=2,
        total_income=Decimal("5000.00"),
        total_expenses=Decimal("3000.00"),
        net_cashflow=Decimal("2000.00"),
        transaction_count=5,
    )
    with pytest.raises(ValidationError):
        metrics.total_income = Decimal("6000.00")
