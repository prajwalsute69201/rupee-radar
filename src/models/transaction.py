"""Canonical transaction data models."""

from __future__ import annotations

from datetime import date as dt_date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TransactionCategory(StrEnum):
    """Supported transaction categorization taxonomy."""

    INCOME = "INCOME"
    GROCERIES = "GROCERIES"
    DINING = "DINING"
    TRANSPORT = "TRANSPORT"
    UTILITIES = "UTILITIES"
    RENT = "RENT"
    HEALTHCARE = "HEALTHCARE"
    ENTERTAINMENT = "ENTERTAINMENT"
    SHOPPING = "SHOPPING"
    SAVINGS = "SAVINGS"
    TRANSFER = "TRANSFER"
    OTHER = "OTHER"


class Transaction(BaseModel):
    """Canonical model representing an individual financial transaction.

    Conventions:
    - id: Unique transaction identifier (e.g., UUID4 or deterministic SHA-256 hash).
    - amount: Signed Decimal where negative represents an outflow/expense and
      positive represents an inflow/income.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(description="Unique identifier for the transaction (UUID or hash)")
    date: dt_date = Field(description="Transaction booking or value date")
    amount: Decimal = Field(
        description="Signed transaction amount: negative for expenses, positive for income"
    )
    description: str = Field(min_length=1, description="Cleaned description or raw narration")
    category: TransactionCategory = Field(description="Assigned expense or income category")
    merchant: str | None = Field(default=None, description="Normalized merchant or payee name")
    account: str | None = Field(default=None, description="Account or card identifier/source")
    is_recurring: bool = Field(
        default=False, description="Flag indicating if transaction is part of a recurring series"
    )
    notes: str | None = Field(default=None, description="Optional user or audit annotations")

    @field_validator("description", mode="before")
    @classmethod
    def normalize_description(cls, value: object) -> object:
        """Strip surrounding whitespace from transaction descriptions."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("Description cannot be empty or solely whitespace.")
            return stripped
        return value

    @property
    def is_expense(self) -> bool:
        """Return True if the transaction represents an expense/outflow (amount < 0)."""
        return self.amount < Decimal("0")
