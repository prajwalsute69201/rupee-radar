"""Unit tests for canonical Transaction model and TransactionCategory enum."""

from __future__ import annotations

from datetime import date as dt_date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.transaction import Transaction, TransactionCategory


def test_transaction_creation_valid() -> None:
    """Verify valid Transaction creation with all canonical fields."""
    txn = Transaction(
        id="txn_12345",
        date=dt_date(2024, 1, 15),
        amount=Decimal("-450.00"),
        description="Swiggy Delivery Bangalore",
        category=TransactionCategory.DINING,
        merchant="Swiggy",
        account="HDFC_SAVINGS_9876",
        is_recurring=False,
        notes="Dinner with family",
    )
    assert txn.id == "txn_12345"
    assert txn.date == dt_date(2024, 1, 15)
    assert txn.amount == Decimal("-450.00")
    assert txn.description == "Swiggy Delivery Bangalore"
    assert txn.category == TransactionCategory.DINING
    assert txn.merchant == "Swiggy"
    assert txn.account == "HDFC_SAVINGS_9876"
    assert txn.is_recurring is False
    assert txn.notes == "Dinner with family"


def test_transaction_is_expense_property() -> None:
    """Verify is_expense correctly identifies outflows vs inflows."""
    expense_txn = Transaction(
        id="txn_exp",
        date=dt_date(2024, 1, 15),
        amount=Decimal("-100.50"),
        description="Coffee",
        category=TransactionCategory.DINING,
    )
    assert expense_txn.is_expense is True

    income_txn = Transaction(
        id="txn_inc",
        date=dt_date(2024, 1, 15),
        amount=Decimal("50000.00"),
        description="Salary",
        category=TransactionCategory.INCOME,
    )
    assert income_txn.is_expense is False

    zero_txn = Transaction(
        id="txn_zero",
        date=dt_date(2024, 1, 15),
        amount=Decimal("0.00"),
        description="Zero transfer",
        category=TransactionCategory.TRANSFER,
    )
    assert zero_txn.is_expense is False


def test_transaction_frozen_immutability(sample_transaction: Transaction) -> None:
    """Verify Transaction instances are immutable (frozen=True)."""
    with pytest.raises(ValidationError):
        sample_transaction.amount = Decimal("999.00")

    with pytest.raises(ValidationError):
        sample_transaction.description = "Changed"


def test_transaction_extra_fields_forbidden() -> None:
    """Verify extra attributes are rejected (extra='forbid')."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Transaction(
            id="txn_extra",
            date=dt_date(2024, 1, 15),
            amount=Decimal("-50.00"),
            description="Tea",
            category=TransactionCategory.DINING,
            unknown_field="unexpected",  # type: ignore[call-arg]
        )


def test_transaction_description_whitespace_normalization() -> None:
    """Verify description validator strips surrounding whitespace."""
    txn = Transaction(
        id="txn_strip",
        date=dt_date(2024, 1, 15),
        amount=Decimal("-75.00"),
        description="   Metro Smart Card Recharge   ",
        category=TransactionCategory.TRANSPORT,
    )
    assert txn.description == "Metro Smart Card Recharge"


def test_transaction_empty_or_whitespace_description_rejected() -> None:
    """Verify empty or whitespace-only descriptions raise ValidationError."""
    with pytest.raises(ValidationError):
        Transaction(
            id="txn_empty",
            date=dt_date(2024, 1, 15),
            amount=Decimal("-10.00"),
            description="",
            category=TransactionCategory.OTHER,
        )

    with pytest.raises(ValidationError):
        Transaction(
            id="txn_spaces",
            date=dt_date(2024, 1, 15),
            amount=Decimal("-10.00"),
            description="    ",
            category=TransactionCategory.OTHER,
        )


def test_transaction_invalid_date_rejected() -> None:
    """Verify invalid date strings or types fail validation."""
    with pytest.raises(ValidationError):
        Transaction(
            id="txn_bad_date",
            date="not-a-valid-date",  # type: ignore[arg-type]
            amount=Decimal("-10.00"),
            description="Test",
            category=TransactionCategory.OTHER,
        )


def test_transaction_invalid_amount_rejected() -> None:
    """Verify non-numeric amount values fail validation."""
    with pytest.raises(ValidationError):
        Transaction(
            id="txn_bad_amount",
            date=dt_date(2024, 1, 15),
            amount="NOT_A_NUMBER",  # type: ignore[arg-type]
            description="Test",
            category=TransactionCategory.OTHER,
        )


def test_transaction_defaults() -> None:
    """Verify default values for optional transaction fields."""
    txn = Transaction(
        id="txn_defaults",
        date=dt_date(2024, 1, 15),
        amount=Decimal("-250.00"),
        description="Book purchase",
        category=TransactionCategory.SHOPPING,
    )
    assert txn.merchant is None
    assert txn.account is None
    assert txn.is_recurring is False
    assert txn.notes is None


def test_transaction_description_non_string_passthrough() -> None:
    """Verify description validator returns value unchanged if not a string."""
    assert Transaction.normalize_description(123) == 123


def test_transaction_category_enum() -> None:
    """Verify TransactionCategory string enum values."""
    assert TransactionCategory.INCOME == "INCOME"
    assert TransactionCategory.GROCERIES == "GROCERIES"
    assert TransactionCategory.DINING == "DINING"
    assert TransactionCategory.TRANSPORT == "TRANSPORT"
    assert TransactionCategory.UTILITIES == "UTILITIES"
    assert TransactionCategory.RENT == "RENT"
    assert TransactionCategory.HEALTHCARE == "HEALTHCARE"
    assert TransactionCategory.ENTERTAINMENT == "ENTERTAINMENT"
    assert TransactionCategory.SHOPPING == "SHOPPING"
    assert TransactionCategory.SAVINGS == "SAVINGS"
    assert TransactionCategory.TRANSFER == "TRANSFER"
    assert TransactionCategory.OTHER == "OTHER"
