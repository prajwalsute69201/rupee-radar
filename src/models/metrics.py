"""Canonical derived financial metrics models."""

from __future__ import annotations

from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .transaction import TransactionCategory


class CategoryBreakdown(BaseModel):
    """Category-level aggregation of transactions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(description="Aggregated transaction category")
    total: Decimal = Field(description="Sum of transaction amounts in this category")
    count: int = Field(ge=0, description="Number of transactions in this category")
    percentage: float = Field(
        ge=0.0, le=100.0, description="Percentage of total expenses or income"
    )


class MonthlyMetrics(BaseModel):
    """Derived summary metrics for a calendar month.

    Sign Convention:
    - total_income: Total positive inflows represented as a positive Decimal.
    - total_expenses: Total outflows stored as a positive Decimal value.
    - net_cashflow: Computed/validated as total_income - total_expenses.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    year: int = Field(ge=1900, le=2100, description="Calendar year")
    month: int = Field(ge=1, le=12, description="Calendar month (1-12)")
    total_income: Decimal = Field(description="Total positive income for the month")
    total_expenses: Decimal = Field(description="Total expenses stored as a positive value")
    net_cashflow: Decimal = Field(description="Net cashflow: total_income - total_expenses")
    by_category: list[CategoryBreakdown] = Field(
        default_factory=list, description="Breakdown per transaction category"
    )
    transaction_count: int = Field(ge=0, description="Total number of transactions analyzed")

    @model_validator(mode="after")
    def validate_net_cashflow(self) -> Self:
        """Validate that net_cashflow strictly equals total_income minus total_expenses."""
        expected = self.total_income - self.total_expenses
        if self.net_cashflow != expected:
            raise ValueError(
                f"net_cashflow ({self.net_cashflow}) does not match "
                f"total_income ({self.total_income}) - total_expenses ({self.total_expenses}) = {expected}."
            )
        return self
