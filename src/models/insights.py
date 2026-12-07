"""Canonical generated insights data models."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .transaction import TransactionCategory


class InsightSeverity(StrEnum):
    """Severity or priority tier for generated financial insights."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class Insight(BaseModel):
    """Canonical model for an automated, grounded financial observation or recommendation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(description="Unique identifier for the insight")
    severity: InsightSeverity = Field(description="Urgency/importance tier")
    title: str = Field(min_length=1, max_length=120, description="Brief headline of the insight")
    message: str = Field(min_length=1, description="Detailed explanatory narrative")
    category: TransactionCategory | None = Field(
        default=None, description="Optional associated category"
    )
    period_start: date = Field(description="Start date of the observation window")
    period_end: date = Field(description="End date of the observation window")
    metadata: dict[str, str | int | float | bool] = Field(
        default_factory=dict, description="Structured quantitative supporting facts"
    )

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        """Ensure period_end is greater than or equal to period_start."""
        if self.period_end < self.period_start:
            raise ValueError(
                f"period_end ({self.period_end}) cannot precede period_start ({self.period_start})."
            )
        return self
