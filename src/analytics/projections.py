"""Projections and annualized cost analytics layer for recurring commitments.

This module converts confirmed recurring transactions (Tasks 4.1-4.3) into forward-looking
financial projections:
1. Annualized Costs (AnnualProjection): Discrete frequency multipliers projecting annual
   spend and monthly equivalents, preserving empirical prediction ranges for variable commitments.
2. Forward Monthly Forecasts (MonthlyForecast): Multi-month forward schedule projections
   accounting for recurring cadence billing offsets and surfacing uncertain/variable billers.
3. Category-Level Rollups (CategoryForecast): Aggregated annual spend by transaction category,
   sorting highest-cost commitments first to drive actionable budget insights.

Financial Domain Grounding:
- Frequency Multipliers over Interval Days:
  Monthly bills charge exactly 12 times a year regardless of whether a month has 28, 30,
  or 31 days. Using 365 / 30 x amount overcounts monthly bills by ~1.4%. Exact integer
  multipliers (weekly=52, biweekly=26, monthly=12, quarterly=4, yearly=1) adhere to
  actual banking debit agreements.
- Range Representation for Variable Commitments:
  For variable auto-debits (utility bills, electricity, postpaid phones), reporting only
  the annualized mean understates peak budget risk. Exposing annualized min, max, and std
  provides empirical confidence bounds for cash-buffer forecasting.
- Absolute Magnitudes:
  In canonical transaction models, expenses/outflows are signed negatively. Projections
  and annualized costs represent positive financial magnitudes (abs()).
- Strict Decimal Quantization:
  All monetary calculations are performed in exact Decimal arithmetic and quantized to
  two decimal places (Decimal("0.01")) using ROUND_HALF_UP, preventing IEEE-754 floating-point
  artifacts.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.analytics.variance_classifier import VarianceProfile, VarianceType
from src.models.recurring import Frequency, RecurringTransaction
from src.models.transaction import TransactionCategory

# Discrete frequency multipliers for annualization (documented rationale: avoids month-length skew)
FREQUENCY_MULTIPLIERS: dict[Frequency, Decimal] = {
    Frequency.WEEKLY: Decimal("52"),
    Frequency.BIWEEKLY: Decimal("26"),
    Frequency.MONTHLY: Decimal("12"),
    Frequency.QUARTERLY: Decimal("4"),
    Frequency.YEARLY: Decimal("1"),
    Frequency.DAILY: Decimal("365"),
}

TWO_PLACES = Decimal("0.01")


def _quantize_inr(value: Decimal) -> Decimal:
    """Quantize decimal value to standard currency precision (2 decimal places)."""
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class AnnualProjection(BaseModel):
    """Annualized cost and monthly equivalent for an individual recurring commitment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    merchant: str = Field(description="Normalized merchant or payee name")
    category: TransactionCategory = Field(description="Transaction spending category")
    frequency: Frequency = Field(description="Cadence frequency of the recurring commitment")
    variance_type: VarianceType = Field(
        description="Amount stability type (FIXED, VARIABLE, or IRREGULAR)"
    )
    annualized_amount: Decimal = Field(
        description="Expected annualized spend based on empirical mean and cadence multiplier"
    )
    annualized_min: Decimal | None = Field(
        default=None,
        description="Lower bound of annualized spend for VARIABLE commitments (min x multiplier)",
    )
    annualized_max: Decimal | None = Field(
        default=None,
        description="Upper bound of annualized spend for VARIABLE commitments (max x multiplier)",
    )
    annualized_std: Decimal | None = Field(
        default=None,
        description="Annualized standard deviation of spend for VARIABLE commitments",
    )
    monthly_equivalent: Decimal = Field(
        description="Monthly normalized cost equivalent (annualized_amount / 12)"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Joint confidence propagating cadence detection and amount variance",
    )
    transaction_ids: list[str] = Field(
        description="Identifiers of underlying transactions supporting this projection"
    )

    @property
    def is_variable(self) -> bool:
        """Return True if commitment has fluctuating amount variance."""
        return self.variance_type == VarianceType.VARIABLE

    @property
    def annualized_range(self) -> tuple[Decimal, Decimal] | None:
        """Return (annualized_min, annualized_max) for variable commitments; None otherwise."""
        if self.is_variable and self.annualized_min is not None and self.annualized_max is not None:
            return (self.annualized_min, self.annualized_max)
        return None


class MonthlyForecast(BaseModel):
    """Forward-looking monthly spending projection across recurring commitments."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    year: int = Field(description="Forecast calendar year")
    month: int = Field(ge=1, le=12, description="Forecast calendar month (1-12)")
    projected_total: Decimal = Field(
        description="Aggregate recurring spend projected for this calendar month"
    )
    projected_by_category: dict[TransactionCategory, Decimal] = Field(
        description="Breakdown of projected monthly recurring spend by category"
    )
    projected_by_merchant: dict[str, Decimal] = Field(
        description="Breakdown of projected monthly recurring spend by merchant name"
    )
    uncertain_merchants: list[str] = Field(
        description="List of variable recurring merchants active this month with uncertain bill amounts"
    )

    @property
    def has_uncertainty(self) -> bool:
        """Return True if one or more active recurring merchants have variable amounts."""
        return len(self.uncertain_merchants) > 0


class CategoryForecast(BaseModel):
    """Annualized spending summary and concentration for a single transaction category."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(description="Transaction spending category")
    annualized_total: Decimal = Field(
        description="Sum of annualized expected spend across recurring commitments in this category"
    )
    annualized_min: Decimal = Field(
        description="Lower bound of annualized spend accounting for variable commitment ranges"
    )
    annualized_max: Decimal = Field(
        description="Upper bound of annualized spend accounting for variable commitment ranges"
    )
    recurring_count: int = Field(
        description="Count of distinct recurring commitments belonging to this category"
    )
    percent_of_total: float = Field(
        ge=0.0,
        le=100.0,
        description="Percentage of total recurring spend represented by this category (0.0-100.0)",
    )


class ProjectionEngine:
    """Calculates forward-looking annualized projections, monthly schedules, and category rollups."""

    def __init__(self, *, months_ahead: int = 12) -> None:
        """Initialize ProjectionEngine.

        Args:
            months_ahead: Number of forward months to project in MonthlyForecast (default 12).
        """
        if months_ahead < 0:
            raise ValueError("months_ahead cannot be negative.")
        self.months_ahead = months_ahead

    def project_recurring(
        self,
        recurring: RecurringTransaction,
        profile: VarianceProfile,
    ) -> AnnualProjection | None:
        """Convert an individual recurring transaction and variance profile into an AnnualProjection.

        Args:
            recurring: Canonical RecurringTransaction instance.
            profile: Associated VarianceProfile from Task 4.3.

        Returns:
            AnnualProjection with annualized metrics and monthly equivalents, or None if amount is 0.
        """
        amount = abs(recurring.amount)
        if amount == Decimal("0"):
            return None

        multiplier = FREQUENCY_MULTIPLIERS.get(recurring.frequency, Decimal("12"))
        annualized_amount = _quantize_inr(amount * multiplier)
        monthly_equivalent = _quantize_inr(annualized_amount / Decimal("12"))

        annualized_min: Decimal | None = None
        annualized_max: Decimal | None = None
        annualized_std: Decimal | None = None

        if profile.variance_type == VarianceType.VARIABLE:
            # Defensive fallback if amount_range was unexpectedly None
            min_val = profile.amount_min if profile.amount_range else profile.amount_mean
            max_val = profile.amount_max if profile.amount_range else profile.amount_mean
            annualized_min = _quantize_inr(min_val * multiplier)
            annualized_max = _quantize_inr(max_val * multiplier)
            annualized_std = _quantize_inr(profile.amount_std * multiplier)

        # Propagate weakest link confidence
        joint_confidence = min(recurring.confidence, profile.confidence)

        return AnnualProjection(
            merchant=recurring.merchant,
            category=recurring.category,
            frequency=recurring.frequency,
            variance_type=profile.variance_type,
            annualized_amount=annualized_amount,
            annualized_min=annualized_min,
            annualized_max=annualized_max,
            annualized_std=annualized_std,
            monthly_equivalent=monthly_equivalent,
            confidence=round(joint_confidence, 2),
            transaction_ids=list(recurring.transaction_ids),
        )

    def forecast_monthly(
        self,
        projections: list[AnnualProjection],
        start: date,
        category_map: dict[str, TransactionCategory] | None = None,
    ) -> list[MonthlyForecast]:
        """Project multi-month forward recurring cash outflows.

        Schedule heuristics:
        - MONTHLY: Expected every month; bills monthly_equivalent.
        - WEEKLY: ~4.33 times a month; bills monthly_equivalent.
        - QUARTERLY: Expected every 3rd month ((month - start_month) % 3 == 0); bills annualized / 4.
        - YEARLY: Expected on the start month; bills annualized_amount.
        - BIWEEKLY: Expected every other month (offset % 2 == 0); bills annualized / 6.

        Args:
            projections: List of AnnualProjection commitments.
            start: Projection starting date anchor.
            category_map: Optional merchant-to-category override map.

        Returns:
            List of MonthlyForecast objects for the next months_ahead calendar months.
        """
        if self.months_ahead <= 0 or not projections:
            return []

        forecasts: list[MonthlyForecast] = []

        for i in range(self.months_ahead):
            # Calculate target calendar year and month with robust cross-year rollover
            total_months = (start.year * 12 + (start.month - 1)) + i
            target_year = total_months // 12
            target_month = (total_months % 12) + 1

            projected_total = Decimal("0.00")
            projected_by_category: dict[TransactionCategory, Decimal] = defaultdict(
                lambda: Decimal("0.00")
            )
            projected_by_merchant: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
            uncertain_merchants: list[str] = []

            for p in projections:
                cat = (category_map.get(p.merchant) if category_map else None) or p.category

                # Determine whether and how much this commitment bills in this target month
                bills_this_month = False
                month_bill = Decimal("0.00")

                if p.frequency in (Frequency.MONTHLY, Frequency.WEEKLY, Frequency.DAILY):
                    bills_this_month = True
                    month_bill = p.monthly_equivalent
                elif p.frequency == Frequency.QUARTERLY:
                    if i % 3 == 0:
                        bills_this_month = True
                        month_bill = _quantize_inr(p.annualized_amount / Decimal("4"))
                elif p.frequency == Frequency.YEARLY:
                    if target_month == start.month:
                        bills_this_month = True
                        month_bill = p.annualized_amount
                elif p.frequency == Frequency.BIWEEKLY:
                    if i % 2 == 0:
                        bills_this_month = True
                        month_bill = _quantize_inr(p.annualized_amount / Decimal("6"))

                if bills_this_month:
                    projected_total += month_bill
                    projected_by_category[cat] += month_bill
                    projected_by_merchant[p.merchant] += month_bill

                    if p.is_variable and p.merchant not in uncertain_merchants:
                        uncertain_merchants.append(p.merchant)

            forecasts.append(
                MonthlyForecast(
                    year=target_year,
                    month=target_month,
                    projected_total=_quantize_inr(projected_total),
                    projected_by_category={
                        k: _quantize_inr(v) for k, v in projected_by_category.items()
                    },
                    projected_by_merchant={
                        k: _quantize_inr(v) for k, v in projected_by_merchant.items()
                    },
                    uncertain_merchants=uncertain_merchants,
                )
            )

        return forecasts

    def forecast_by_category(
        self,
        projections: list[AnnualProjection],
    ) -> list[CategoryForecast]:
        """Aggregate annualized commitments by category, sorted by total spend descending.

        Args:
            projections: List of AnnualProjection commitments.

        Returns:
            List of CategoryForecast instances sorted by annualized_total descending.
        """
        if not projections:
            return []

        grouped: dict[TransactionCategory, list[AnnualProjection]] = defaultdict(list)
        for p in projections:
            grouped[p.category].append(p)

        # Compute grand total for percentage calculation
        grand_total = sum((p.annualized_amount for p in projections), Decimal("0.00"))

        results: list[CategoryForecast] = []
        for cat, items in grouped.items():
            cat_total = sum([p.annualized_amount for p in items], Decimal("0.00"))
            cat_min = sum(
                [
                    p.annualized_min if p.annualized_min is not None else p.annualized_amount
                    for p in items
                ],
                Decimal("0.00"),
            )
            cat_max = sum(
                [
                    p.annualized_max if p.annualized_max is not None else p.annualized_amount
                    for p in items
                ],
                Decimal("0.00"),
            )

            pct = (
                round(float((cat_total / grand_total) * Decimal("100.0")), 2)
                if grand_total > Decimal("0")
                else 0.0
            )

            results.append(
                CategoryForecast(
                    category=cat,
                    annualized_total=_quantize_inr(cat_total),
                    annualized_min=_quantize_inr(cat_min),
                    annualized_max=_quantize_inr(cat_max),
                    recurring_count=len(items),
                    percent_of_total=min(100.0, max(0.0, pct)),
                )
            )

        # Sort descending by annualized_total (most expensive categories first)
        results.sort(key=lambda item: item.annualized_total, reverse=True)
        return results

    def project_all(
        self,
        recurring: Sequence[tuple[RecurringTransaction, VarianceProfile]],
        start: date | None = None,
    ) -> tuple[list[AnnualProjection], list[MonthlyForecast], list[CategoryForecast]]:
        """Run annualization, monthly scheduling, and category rollups in a single pass.

        Args:
            recurring: Sequence of (RecurringTransaction, VarianceProfile) pairs.
            start: Optional start date anchor (defaults to earliest start_date or today).

        Returns:
            Tuple of (AnnualProjections, MonthlyForecasts, CategoryForecasts).
        """
        if not recurring:
            return ([], [], [])

        projections: list[AnnualProjection] = []
        for rec, prof in recurring:
            proj = self.project_recurring(rec, prof)
            if proj is not None:
                projections.append(proj)

        start_date = start if start is not None else recurring[0][0].start_date
        monthly = self.forecast_monthly(projections, start=start_date)
        by_category = self.forecast_by_category(projections)

        return (projections, monthly, by_category)
