"""Canonical recurring payment and mandate data models."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .transaction import TransactionCategory


class Frequency(StrEnum):
    """Recurrence interval cadence."""

    DAILY = "DAILY"
    WEEKLY = "WEEKLY"
    BIWEEKLY = "BIWEEKLY"
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"
    YEARLY = "YEARLY"


class RecurringTransaction(BaseModel):
    """Canonical model for a recurring commitment, subscription, or mandate."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(description="Unique identifier for the recurring series")
    merchant: str = Field(description="Normalized merchant or payee name")
    category: TransactionCategory = Field(description="Transaction category for recurring payment")
    amount: Decimal = Field(description="Typical amount per occurrence")
    frequency: Frequency = Field(description="Cadence of recurrence")
    start_date: date = Field(description="Start date of the detected recurring series")
    end_date: date | None = Field(
        default=None, description="Optional cancellation or mandate end date"
    )
    next_expected_date: date | None = Field(
        default=None, description="Next forecasted recurrence date"
    )
    confidence: float = Field(
        ge=0.0, le=1.0, description="Detection confidence score between 0.0 and 1.0"
    )
    transaction_ids: list[str] = Field(
        default_factory=list, description="IDs of underlying transactions in the series"
    )

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        """Ensure end_date is greater than or equal to start_date when both are provided."""
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError(
                f"end_date ({self.end_date}) cannot precede start_date ({self.start_date})."
            )
        return self
