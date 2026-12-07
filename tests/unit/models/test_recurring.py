"""Unit tests for RecurringTransaction model and Frequency enum."""

from __future__ import annotations

from datetime import date as dt_date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.recurring import Frequency, RecurringTransaction
from src.models.transaction import TransactionCategory


def test_recurring_transaction_creation_valid() -> None:
    """Verify valid RecurringTransaction instance with all fields."""
    rec = RecurringTransaction(
        id="rec_netflix_01",
        merchant="Netflix India",
        category=TransactionCategory.ENTERTAINMENT,
        amount=Decimal("649.00"),
        frequency=Frequency.MONTHLY,
        start_date=dt_date(2023, 1, 1),
        end_date=dt_date(2024, 1, 1),
        next_expected_date=dt_date(2024, 2, 1),
        confidence=0.95,
        transaction_ids=["txn_1", "txn_2", "txn_3"],
    )
    assert rec.id == "rec_netflix_01"
    assert rec.merchant == "Netflix India"
    assert rec.category == TransactionCategory.ENTERTAINMENT
    assert rec.amount == Decimal("649.00")
    assert rec.frequency == Frequency.MONTHLY
    assert rec.start_date == dt_date(2023, 1, 1)
    assert rec.end_date == dt_date(2024, 1, 1)
    assert rec.next_expected_date == dt_date(2024, 2, 1)
    assert rec.confidence == 0.95
    assert rec.transaction_ids == ["txn_1", "txn_2", "txn_3"]


def test_recurring_transaction_ongoing_no_end_date() -> None:
    """Verify RecurringTransaction allows ongoing subscriptions with end_date=None."""
    rec = RecurringTransaction(
        id="rec_spotify_01",
        merchant="Spotify",
        category=TransactionCategory.ENTERTAINMENT,
        amount=Decimal("119.00"),
        frequency=Frequency.MONTHLY,
        start_date=dt_date(2023, 6, 1),
        confidence=0.88,
    )
    assert rec.end_date is None
    assert rec.next_expected_date is None
    assert rec.transaction_ids == []


def test_recurring_transaction_date_ordering_validation() -> None:
    """Verify end_date cannot precede start_date."""
    # Same start and end date is valid
    rec = RecurringTransaction(
        id="rec_same_date",
        merchant="Gym",
        category=TransactionCategory.HEALTHCARE,
        amount=Decimal("2000.00"),
        frequency=Frequency.MONTHLY,
        start_date=dt_date(2024, 1, 1),
        end_date=dt_date(2024, 1, 1),
        confidence=0.75,
    )
    assert rec.start_date == rec.end_date

    # Preceding end_date must raise ValidationError
    with pytest.raises(ValidationError, match="cannot precede start_date"):
        RecurringTransaction(
            id="rec_bad_date",
            merchant="Gym",
            category=TransactionCategory.HEALTHCARE,
            amount=Decimal("2000.00"),
            frequency=Frequency.MONTHLY,
            start_date=dt_date(2024, 6, 1),
            end_date=dt_date(2024, 1, 1),
            confidence=0.75,
        )


def test_recurring_transaction_confidence_bounds() -> None:
    """Verify confidence must be strictly within [0.0, 1.0]."""
    # 0.0 and 1.0 boundary values are valid
    rec_min = RecurringTransaction(
        id="rec_min",
        merchant="Shop",
        category=TransactionCategory.SHOPPING,
        amount=Decimal("100.00"),
        frequency=Frequency.WEEKLY,
        start_date=dt_date(2024, 1, 1),
        confidence=0.0,
    )
    assert rec_min.confidence == 0.0

    rec_max = RecurringTransaction(
        id="rec_max",
        merchant="Shop",
        category=TransactionCategory.SHOPPING,
        amount=Decimal("100.00"),
        frequency=Frequency.WEEKLY,
        start_date=dt_date(2024, 1, 1),
        confidence=1.0,
    )
    assert rec_max.confidence == 1.0

    # Values outside [0.0, 1.0] must raise ValidationError
    with pytest.raises(ValidationError):
        RecurringTransaction(
            id="rec_neg_conf",
            merchant="Shop",
            category=TransactionCategory.SHOPPING,
            amount=Decimal("100.00"),
            frequency=Frequency.WEEKLY,
            start_date=dt_date(2024, 1, 1),
            confidence=-0.01,
        )

    with pytest.raises(ValidationError):
        RecurringTransaction(
            id="rec_over_conf",
            merchant="Shop",
            category=TransactionCategory.SHOPPING,
            amount=Decimal("100.00"),
            frequency=Frequency.WEEKLY,
            start_date=dt_date(2024, 1, 1),
            confidence=1.01,
        )


def test_recurring_transaction_frozen_immutability() -> None:
    """Verify RecurringTransaction cannot be mutated after creation."""
    rec = RecurringTransaction(
        id="rec_frozen",
        merchant="Broadband",
        category=TransactionCategory.UTILITIES,
        amount=Decimal("999.00"),
        frequency=Frequency.MONTHLY,
        start_date=dt_date(2024, 1, 1),
        confidence=0.9,
    )
    with pytest.raises(ValidationError):
        rec.amount = Decimal("1099.00")


def test_recurring_transaction_extra_forbidden() -> None:
    """Verify extra attributes are rejected."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        RecurringTransaction(
            id="rec_extra",
            merchant="Broadband",
            category=TransactionCategory.UTILITIES,
            amount=Decimal("999.00"),
            frequency=Frequency.MONTHLY,
            start_date=dt_date(2024, 1, 1),
            confidence=0.9,
            extra_field="disallowed",  # type: ignore[call-arg]
        )


def test_frequency_enum_values() -> None:
    """Verify Frequency enum string representations."""
    assert Frequency.DAILY == "DAILY"
    assert Frequency.WEEKLY == "WEEKLY"
    assert Frequency.BIWEEKLY == "BIWEEKLY"
    assert Frequency.MONTHLY == "MONTHLY"
    assert Frequency.QUARTERLY == "QUARTERLY"
    assert Frequency.YEARLY == "YEARLY"
