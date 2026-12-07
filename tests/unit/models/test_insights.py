"""Unit tests for canonical Insight model and InsightSeverity enum."""

from __future__ import annotations

from datetime import date as dt_date

import pytest
from pydantic import ValidationError

from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory


def test_insight_creation_valid() -> None:
    """Verify valid Insight instance creation with all fields."""
    insight = Insight(
        id="ins_dining_surge_01",
        severity=InsightSeverity.WARNING,
        title="Dining spend increased by 35% this month",
        message="You spent INR 14,500 on dining in January, compared to an average of INR 10,700.",
        category=TransactionCategory.DINING,
        period_start=dt_date(2024, 1, 1),
        period_end=dt_date(2024, 1, 31),
        metadata={
            "delta_percentage": 35.5,
            "current_spend": 14500,
            "benchmark_spend": 10700,
            "flagged": True,
        },
    )
    assert insight.id == "ins_dining_surge_01"
    assert insight.severity == InsightSeverity.WARNING
    assert insight.title == "Dining spend increased by 35% this month"
    assert insight.message.startswith("You spent INR 14,500")
    assert insight.category == TransactionCategory.DINING
    assert insight.period_start == dt_date(2024, 1, 1)
    assert insight.period_end == dt_date(2024, 1, 31)
    assert insight.metadata["delta_percentage"] == 35.5
    assert insight.metadata["flagged"] is True


def test_insight_period_ordering_validation() -> None:
    """Verify period_end cannot precede period_start."""
    # Same start and end date is valid (single day observation)
    ins = Insight(
        id="ins_day",
        severity=InsightSeverity.INFO,
        title="Single day large expense",
        message="High transaction observed on 15 Jan.",
        period_start=dt_date(2024, 1, 15),
        period_end=dt_date(2024, 1, 15),
    )
    assert ins.period_start == ins.period_end

    # Preceding end date must fail validation
    with pytest.raises(ValidationError, match="cannot precede period_start"):
        Insight(
            id="ins_invalid_dates",
            severity=InsightSeverity.CRITICAL,
            title="Overdraft limit warning",
            message="Account balance dipped below zero.",
            period_start=dt_date(2024, 1, 31),
            period_end=dt_date(2024, 1, 1),
        )


def test_insight_title_length_bounds() -> None:
    """Verify title length constraints: 1 <= len(title) <= 120."""
    # Min length 1
    ins_short = Insight(
        id="ins_short",
        severity=InsightSeverity.INFO,
        title="X",
        message="Short headline notification.",
        period_start=dt_date(2024, 1, 1),
        period_end=dt_date(2024, 1, 31),
    )
    assert ins_short.title == "X"

    # Empty title rejected
    with pytest.raises(ValidationError):
        Insight(
            id="ins_empty_title",
            severity=InsightSeverity.INFO,
            title="",
            message="Empty title notification.",
            period_start=dt_date(2024, 1, 1),
            period_end=dt_date(2024, 1, 31),
        )

    # Max length 120
    max_title = "A" * 120
    ins_max = Insight(
        id="ins_max",
        severity=InsightSeverity.INFO,
        title=max_title,
        message="120 character title.",
        period_start=dt_date(2024, 1, 1),
        period_end=dt_date(2024, 1, 31),
    )
    assert len(ins_max.title) == 120

    # > 120 rejected
    with pytest.raises(ValidationError):
        Insight(
            id="ins_over_title",
            severity=InsightSeverity.INFO,
            title="A" * 121,
            message="Too long title.",
            period_start=dt_date(2024, 1, 1),
            period_end=dt_date(2024, 1, 31),
        )


def test_insight_message_non_empty() -> None:
    """Verify message cannot be empty."""
    with pytest.raises(ValidationError):
        Insight(
            id="ins_empty_msg",
            severity=InsightSeverity.INFO,
            title="Valid Title",
            message="",
            period_start=dt_date(2024, 1, 1),
            period_end=dt_date(2024, 1, 31),
        )


def test_insight_severity_enum_values() -> None:
    """Verify InsightSeverity enum string representations."""
    assert InsightSeverity.INFO == "INFO"
    assert InsightSeverity.WARNING == "WARNING"
    assert InsightSeverity.CRITICAL == "CRITICAL"


def test_insight_frozen_immutability() -> None:
    """Verify Insight instances are immutable."""
    ins = Insight(
        id="ins_frozen",
        severity=InsightSeverity.INFO,
        title="Budget on track",
        message="Monthly expenses are within projected limit.",
        period_start=dt_date(2024, 1, 1),
        period_end=dt_date(2024, 1, 31),
    )
    with pytest.raises(ValidationError):
        ins.title = "Modified Title"
