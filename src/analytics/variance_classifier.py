"""Variance and fixed-vs-variable classification layer for recurring payment analytics.

This module consumes confirmed recurring clusters (CadenceMatch from Task 4.2)
and classifies them into FIXED, VARIABLE, or IRREGULAR payment types based on
amount stability (coefficient of variation, CV), computing statistical features
(mean, sample stdev, min, max, range, confidence) required for downstream forecasting.

Financial Domain Grounding:
- Recurring commitments in personal finance repeat by temporal cadence, but may or
  may not carry fixed amounts:
  * FIXED (CV <= 0.05): Amounts remain constant over time (rent, loan EMIs, OTT
    subscriptions, insurance premiums), allowing only minor rounding noise.
  * VARIABLE (0.05 < CV <= 0.20): Payments occur predictably on schedule but fluctuate
    in amount based on consumption (electricity bills, mobile postpaid plans, water/gas
    utilities). Storing a single fixed amount for variable bills is semantically lossy;
    forecasting requires an empirical prediction interval (amount_range).
  * IRREGULAR (CV > 0.20): Amounts fluctuate too wildly for dependable recurring
    projection, even if cadence matches.
- Scale Independence:
  The coefficient of variation (sample stdev / mean) provides scale-independent
  normalization. A ₹50 fluctuation on a ₹500 bill (CV=10%) and a ₹500 fluctuation on a
  ₹5,000 bill (CV=10%) are evaluated identically.

Integration Contract (Downstream Forecasting & RecurringAnalyzer):
    ```python
    # In a future RecurringAnalyzer (Task 4.4+):
    profile = variance_classifier.classify(cluster, amounts)
    if profile.is_predictable:
        recurring = RecurringTransaction(
            id=cluster.transaction_ids[0],
            merchant=cluster.merchant,
            category=first_txn.category,
            amount=profile.suggested_recurring_amount or profile.amount_mean,
            frequency=cluster.frequency,
            start_date=cluster.start_date,
            end_date=cluster.end_date,
            next_expected_date=cluster.next_expected_date,
            confidence=cluster.confidence,
            transaction_ids=cluster.transaction_ids,
        )
        if profile.variance_type == VarianceType.VARIABLE:
            # Downstream forecasting must use prediction_bounds, not the single mean
            recurring.notes = f"[VARIABLE_RANGE: {profile.amount_range}]"
    ```
"""

from __future__ import annotations

import statistics
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.analytics.cadence_clusterer import CadenceMatch


class VarianceType(StrEnum):
    """Classification of amount stability for recurring payment commitments."""

    FIXED = "FIXED"
    VARIABLE = "VARIABLE"
    IRREGULAR = "IRREGULAR"


class VarianceProfile(BaseModel):
    """Statistical profile and classification of amount variance for a recurring cluster."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    variance_type: VarianceType = Field(
        description="Amount stability classification (FIXED, VARIABLE, or IRREGULAR)"
    )
    amount_mean: Decimal = Field(
        description="Empirical mean transaction amount (normalized to positive)"
    )
    amount_std: Decimal = Field(description="Sample standard deviation of transaction amounts")
    amount_cv: float = Field(
        description="Coefficient of variation (sample stdev / mean) of transaction amounts"
    )
    amount_min: Decimal = Field(description="Minimum transaction amount observed in the cluster")
    amount_max: Decimal = Field(description="Maximum transaction amount observed in the cluster")
    amount_range: tuple[Decimal, Decimal] | None = Field(
        default=None,
        description="Prediction interval (min, max) populated exclusively for VARIABLE clusters",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score in the variance classification between 0.0 and 1.0",
    )
    sample_count: int = Field(
        description="Total count of underlying transactions analyzed in the cluster"
    )

    @property
    def is_predictable(self) -> bool:
        """Return True if variance is sufficiently bounded for future forecasting."""
        return self.variance_type != VarianceType.IRREGULAR and self.confidence >= 0.5

    @property
    def suggested_recurring_amount(self) -> Decimal | None:
        """Return amount_mean if FIXED; None for VARIABLE (use prediction_bounds instead)."""
        return self.amount_mean if self.variance_type == VarianceType.FIXED else None

    @property
    def prediction_bounds(self) -> tuple[Decimal, Decimal] | None:
        """Return (amount_min, amount_max) if VARIABLE; None otherwise."""
        return self.amount_range if self.variance_type == VarianceType.VARIABLE else None


class VarianceClassifier:
    """Classifies recurring clusters into FIXED, VARIABLE, or IRREGULAR amount profiles."""

    def __init__(
        self,
        *,
        fixed_cv_threshold: float = 0.05,
        variable_cv_threshold: float = 0.20,
    ) -> None:
        """Initialize VarianceClassifier with customizable CV decision boundaries.

        Args:
            fixed_cv_threshold: Maximum CV to qualify as FIXED (default 0.05, allowing minor noise).
            variable_cv_threshold: Maximum CV to qualify as VARIABLE (default 0.20).
        """
        if fixed_cv_threshold < 0.0:
            raise ValueError("fixed_cv_threshold must be non-negative.")
        if variable_cv_threshold < fixed_cv_threshold:
            raise ValueError("variable_cv_threshold cannot be smaller than fixed_cv_threshold.")

        self.fixed_cv_threshold = fixed_cv_threshold
        self.variable_cv_threshold = variable_cv_threshold

    def compute_base_confidence(self, sample_count: int) -> float:
        """Calculate base confidence from sample size (6+ samples -> 1.0, 3 samples -> 0.5)."""
        if sample_count <= 0:
            return 0.0
        return min(1.0, sample_count / 6.0)

    def classify(
        self,
        match: CadenceMatch,
        amounts: list[Decimal],
    ) -> VarianceProfile:
        """Classify a CadenceMatch cluster into a VarianceProfile using its underlying amounts.

        Args:
            match: Confirmed CadenceMatch cluster from Task 4.2.
            amounts: Actual signed or unsigned transaction amounts for the cluster.

        Returns:
            Frozen VarianceProfile with variance type, empirical moments, and prediction bounds.

        Raises:
            ValueError: If amounts count does not match match.transaction_ids count (when n >= 2).
        """
        # Step 1: Input validation
        if not amounts:
            return VarianceProfile(
                variance_type=VarianceType.IRREGULAR,
                amount_mean=Decimal("0.00"),
                amount_std=Decimal("0.00"),
                amount_cv=0.0,
                amount_min=Decimal("0.00"),
                amount_max=Decimal("0.00"),
                amount_range=None,
                confidence=0.0,
                sample_count=0,
            )

        if len(amounts) < 2:
            val = Decimal(str(round(abs(float(amounts[0])), 2)))
            return VarianceProfile(
                variance_type=VarianceType.IRREGULAR,
                amount_mean=val,
                amount_std=Decimal("0.00"),
                amount_cv=0.0,
                amount_min=val,
                amount_max=val,
                amount_range=None,
                confidence=0.0,
                sample_count=len(amounts),
            )

        if len(amounts) != len(match.transaction_ids):
            raise ValueError(
                f"Amounts count ({len(amounts)}) does not match transaction IDs count "
                f"({len(match.transaction_ids)})."
            )

        # Step 2: Recompute statistics from raw amounts (normalize to absolute value)
        abs_amounts = [float(abs(a)) for a in amounts]
        mean_val = statistics.mean(abs_amounts)

        # Handle zero-mean edge case (data errors or zeroed amounts)
        if mean_val == 0.0:
            return VarianceProfile(
                variance_type=VarianceType.IRREGULAR,
                amount_mean=Decimal("0.00"),
                amount_std=Decimal("0.00"),
                amount_cv=0.0,
                amount_min=Decimal("0.00"),
                amount_max=Decimal("0.00"),
                amount_range=None,
                confidence=0.0,
                sample_count=len(amounts),
            )

        std_val = statistics.stdev(abs_amounts)
        cv = float(std_val / mean_val)

        # Step 3: Classify variance type
        if cv <= self.fixed_cv_threshold:
            variance_type = VarianceType.FIXED
        elif cv <= self.variable_cv_threshold:
            variance_type = VarianceType.VARIABLE
        else:
            variance_type = VarianceType.IRREGULAR

        # Step 4: Compute confidence score
        if variance_type == VarianceType.FIXED:
            # Identical amounts carry absolute confidence
            if cv == 0.0:
                confidence = 1.0
            else:
                confidence = max(0.0, 1.0 - (cv / self.fixed_cv_threshold))
        elif variance_type == VarianceType.VARIABLE:
            base_conf = self.compute_base_confidence(len(amounts))
            penalty_range = self.variable_cv_threshold - self.fixed_cv_threshold
            penalty_ratio = (
                (cv - self.fixed_cv_threshold) / penalty_range if penalty_range > 0.0 else 0.0
            )
            confidence = max(0.40, base_conf * (1.0 - 0.5 * penalty_ratio))
        else:
            confidence = 0.0

        confidence = min(1.0, max(0.0, confidence))

        # Step 5: Construct VarianceProfile
        amount_min = Decimal(str(round(min(abs_amounts), 2)))
        amount_max = Decimal(str(round(max(abs_amounts), 2)))
        amount_range = (amount_min, amount_max) if variance_type == VarianceType.VARIABLE else None

        return VarianceProfile(
            variance_type=variance_type,
            amount_mean=Decimal(str(round(mean_val, 2))),
            amount_std=Decimal(str(round(std_val, 2))),
            amount_cv=round(cv, 4),
            amount_min=amount_min,
            amount_max=amount_max,
            amount_range=amount_range,
            confidence=round(confidence, 2),
            sample_count=len(amounts),
        )

    def classify_batch(
        self,
        matches: list[CadenceMatch],
        amounts_by_id: dict[str, list[Decimal]],
    ) -> list[VarianceProfile]:
        """Classify a batch of CadenceMatch clusters.

        Args:
            matches: List of CadenceMatch clusters.
            amounts_by_id: Mapping of identifier (merchant name or transaction ID)
                to list of transaction amounts.

        Returns:
            List of VarianceProfile instances corresponding to each match.
        """
        profiles: list[VarianceProfile] = []
        for match in matches:
            amounts = (
                amounts_by_id.get(match.merchant)
                or (amounts_by_id.get(match.transaction_ids[0]) if match.transaction_ids else None)
                or []
            )
            profiles.append(self.classify(match, amounts))
        return profiles
