"""Temporal cadence clustering layer for personal finance recurring-payment analytics.

This module groups transaction candidates by counterparty and amount stability,
computes inter-arrival day intervals, and classifies temporal cadence into standard
frequencies (weekly, biweekly, monthly, quarterly, yearly) using tolerance bands and
skipped-interval heuristics.

Design Principles & Realities of Cadence Detection:
1. Amount-First Clustering:
   Grouping by stable transaction amount before analyzing inter-arrival deltas
   outperforms cadence-first approaches on real-world bank statements. A high
   coefficient of variation (CV > 0.20) flags misclustered general merchants
   (e.g., ad-hoc payments to Amazon or Swiggy).
2. Tolerance Bands over Exact Deltas:
   Monthly bills vary naturally due to month-length differences (28 to 31 days),
   weekends, and bank holidays. Production systems apply tolerance windows:
   - Weekly: 7 ± 2 days
   - Biweekly: 14 ± 3 days
   - Monthly: 30 ± 4 days (covers 26 to 34 days)
   - Quarterly: 91 ± 10 days
   - Yearly: 365 ± 21 days
   A valid cadence requires >= 80% of deltas to fall within the tolerance band.
3. Skipped-Interval Tolerance:
   If a single interval is roughly 2x the nominal cadence (e.g. 60 days for a monthly
   subscription) while remaining intervals conform, the cluster is accepted with
   reduced confidence to handle paused or skipped cycles.
4. Outlier Resistance:
   For series with 5 or more intervals, extreme min and max deltas are trimmed before
   computing interval statistics (mean and standard deviation) to prevent single outliers
   from distorting interval variance.
5. Daily Excluded:
   True daily recurring commitments do not exist on Indian mandate rails (NACH, UPI AutoPay).
   Excluding Daily avoids false-positive clusters from daily retail spending.

Integration Contract (Downstream RecurringTransaction Construction):
    ```python
    # In a future RecurringAnalyzer (Task 4.3+):
    for cluster in result.clusters:
        if cluster.is_viable:
            recurring = RecurringTransaction(
                id=hashlib.sha256(
                    f"{cluster.merchant}|{cluster.frequency}".encode()
                ).hexdigest()[:16],
                merchant=cluster.merchant,
                category=first_txn.category,
                amount=cluster.amount_mean,
                frequency=cluster.frequency,
                start_date=cluster.start_date,
                end_date=cluster.end_date,
                next_expected_date=cluster.next_expected_date,
                confidence=cluster.confidence,
                transaction_ids=cluster.transaction_ids,
            )
    ```
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.analytics.recurring_detector import MandateRail, MandateSignal
from src.models.recurring import Frequency
from src.models.transaction import Transaction

# Nominal interval lengths in calendar days
NOMINAL_INTERVAL_DAYS: dict[Frequency, int] = {
    Frequency.WEEKLY: 7,
    Frequency.BIWEEKLY: 14,
    Frequency.MONTHLY: 30,
    Frequency.QUARTERLY: 91,
    Frequency.YEARLY: 365,
}

# Default cadence tolerance bands in days (nominal ± tolerance)
DEFAULT_CADENCE_TOLERANCES: dict[Frequency, int] = {
    Frequency.WEEKLY: 2,  # 7 ± 2
    Frequency.BIWEEKLY: 3,  # 14 ± 3
    Frequency.MONTHLY: 4,  # 30 ± 4 (handles 28-31 day months + weekend rollovers)
    Frequency.QUARTERLY: 10,  # 91 ± 10
    Frequency.YEARLY: 21,  # 365 ± 21
}


class CadenceMatch(BaseModel):
    """Structured result representing a successfully classified recurring cadence cluster."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    merchant: str = Field(description="Normalized merchant or counterparty name")
    frequency: Frequency = Field(description="Detected recurrence frequency cadence")
    confidence: float = Field(
        ge=0.0, le=1.0, description="Heuristic cadence confidence score between 0.0 and 1.0"
    )
    mean_interval_days: float = Field(
        description="Trimmed mean inter-arrival interval in calendar days"
    )
    interval_std_days: float = Field(
        description="Trimmed standard deviation of inter-arrival intervals"
    )
    transaction_ids: list[str] = Field(
        description="IDs of underlying transactions constituting the series"
    )
    start_date: date = Field(description="Earliest transaction date in the series")
    end_date: date = Field(description="Latest transaction date in the series")
    next_expected_date: date | None = Field(
        default=None, description="Projected date for the next recurring occurrence"
    )
    amount_mean: Decimal = Field(
        description="Mean absolute amount across the recurring transactions"
    )
    amount_cv: float = Field(
        description="Coefficient of variation (std / mean) for transaction amounts"
    )
    is_irregular: bool = Field(
        default=False, description="True if no recognized cadence fit within tolerance bands"
    )

    @property
    def is_viable(self) -> bool:
        """Return True if cluster represents a viable recurring payment candidate."""
        return not self.is_irregular and self.confidence >= 0.5


class ClusterResult(BaseModel):
    """Aggregate output from cadence clustering across all transaction groups."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    clusters: list[CadenceMatch] = Field(description="List of detected cadence clusters")
    rejected_clusters: int = Field(
        description="Number of groups rejected due to insufficient occurrences or unstable amounts"
    )


class CadenceClusterer:
    """Clusters transactions by counterparty and amount, and classifies recurrence cadence."""

    def __init__(
        self,
        *,
        min_occurrences: int = 3,
        amount_cv_threshold: float = 0.20,
        cadence_tolerance_days: dict[Frequency, int] | None = None,
    ) -> None:
        """Initialize CadenceClusterer with configurable stability and cadence thresholds.

        Args:
            min_occurrences: Minimum number of transactions required to establish a cadence (>= 2).
            amount_cv_threshold: Maximum allowable coefficient of variation in transaction amounts.
            cadence_tolerance_days: Optional custom tolerance map per frequency.
        """
        if min_occurrences < 2:
            raise ValueError("min_occurrences must be at least 2 to compute interval deltas.")
        self.min_occurrences = min_occurrences
        self.amount_cv_threshold = amount_cv_threshold
        self.cadence_tolerance_days = (
            cadence_tolerance_days
            if cadence_tolerance_days is not None
            else dict(DEFAULT_CADENCE_TOLERANCES)
        )

    def cluster(
        self,
        signals: Sequence[Any],
        transactions: Sequence[Transaction] | None = None,
    ) -> ClusterResult:
        """Cluster transactions by counterparty and amount stability, and classify cadence.

        Args:
            signals: Sequence of MandateSignal objects, or sequence of (MandateSignal, Transaction)
                pre-joined pairs.
            transactions: Optional sequence of Transaction objects corresponding to signals.

        Returns:
            ClusterResult containing detected CadenceMatch clusters and rejected group counts.
        """
        if not signals:
            return ClusterResult(clusters=[], rejected_clusters=0)

        # Step 1: Join signals to transactions
        pairs: list[tuple[MandateSignal, Transaction]] = []
        rejected_clusters = 0

        first_item = signals[0]
        if isinstance(first_item, tuple) and len(first_item) == 2:
            for item in signals:
                if isinstance(item, tuple) and len(item) == 2:
                    s, t = item
                    if isinstance(s, MandateSignal) and isinstance(t, Transaction):
                        pairs.append((s, t))
                    else:
                        rejected_clusters += 1
        elif transactions is not None:
            txn_by_id = {t.id: t for t in transactions}
            has_transaction_ids = any(
                getattr(s, "transaction_id", None) is not None
                for s in signals
                if isinstance(s, MandateSignal)
            )

            if has_transaction_ids:
                for s in signals:
                    if isinstance(s, MandateSignal):
                        tid = getattr(s, "transaction_id", None)
                        if tid and tid in txn_by_id:
                            pairs.append((s, txn_by_id[tid]))
                        else:
                            rejected_clusters += 1
            elif len(signals) == len(transactions):
                for s, t in zip(signals, transactions, strict=True):
                    if isinstance(s, MandateSignal) and isinstance(t, Transaction):
                        pairs.append((s, t))
            else:
                # Fallback: match by counterparty to merchant/description
                for s in signals:
                    if isinstance(s, MandateSignal) and s.counterparty:
                        cp = s.counterparty.upper()
                        matched_txns = [
                            t
                            for t in transactions
                            if cp in (t.merchant or "").upper() or cp in t.description.upper()
                        ]
                        for mt in matched_txns:
                            pairs.append((s, mt))

        if not pairs:
            return ClusterResult(clusters=[], rejected_clusters=rejected_clusters)

        # Step 2: Group by (counterparty, rail)
        groups: dict[tuple[str, MandateRail], list[tuple[MandateSignal, Transaction]]] = (
            defaultdict(list)
        )
        for signal, txn in pairs:
            merchant_name = signal.counterparty or txn.merchant or txn.description
            rail = signal.rail
            groups[(merchant_name, rail)].append((signal, txn))

        clusters: list[CadenceMatch] = []

        for (merchant, _rail), group_items in groups.items():
            # Check minimum occurrences
            if len(group_items) < self.min_occurrences:
                rejected_clusters += 1
                continue

            # Step 3: Amount stability check (use absolute amount since expenses are negative)
            amounts = [float(abs(txn.amount)) for _, txn in group_items]
            amount_mean_float = statistics.mean(amounts)
            amount_std_float = statistics.stdev(amounts) if len(amounts) > 1 else 0.0
            amount_cv = (amount_std_float / amount_mean_float) if amount_mean_float > 0.0 else 0.0

            if amount_cv > self.amount_cv_threshold:
                rejected_clusters += 1
                continue

            # Step 4: Sort by date and compute inter-arrival deltas
            sorted_items = sorted(group_items, key=lambda pair: pair[1].date)
            dates = [txn.date for _, txn in sorted_items]
            tx_ids = [txn.id for _, txn in sorted_items]
            start_date = dates[0]
            end_date = dates[-1]

            deltas = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
            if not deltas:
                rejected_clusters += 1
                continue

            # Outlier resistance: trim one extreme delta from each end if len(deltas) >= 5
            if len(deltas) >= 5:
                sorted_deltas = sorted(deltas)
                trimmed_deltas = sorted_deltas[1:-1]
            else:
                trimmed_deltas = deltas

            mean_interval_days = statistics.mean(trimmed_deltas)
            interval_std_days = statistics.stdev(trimmed_deltas) if len(trimmed_deltas) > 1 else 0.0

            # Step 5: Cadence classification across supported frequencies
            fits: list[tuple[Frequency, float, bool, float, int]] = []

            for freq, tol in self.cadence_tolerance_days.items():
                nominal = NOMINAL_INTERVAL_DAYS[freq]
                min_band = nominal - tol
                max_band = nominal + tol

                matching_deltas = [d for d in deltas if min_band <= d <= max_band]
                match_ratio = len(matching_deltas) / len(deltas)

                if match_ratio >= 0.80:
                    non_matching = [d for d in deltas if not (min_band <= d <= max_band)]
                    is_skipped = len(non_matching) == 1 and (
                        2 * min_band <= non_matching[0] <= 2 * max_band
                    )
                    tightness_std = (
                        statistics.stdev(matching_deltas) if len(matching_deltas) > 1 else 0.0
                    )
                    fits.append((freq, match_ratio, is_skipped, tightness_std, tol))
                else:
                    # Check skipped-interval exception: exactly one delta is ~2x nominal, remaining >= 80%
                    double_deltas = [
                        (idx, d)
                        for idx, d in enumerate(deltas)
                        if 2 * min_band <= d <= 2 * max_band
                    ]
                    if len(double_deltas) == 1:
                        skip_idx = double_deltas[0][0]
                        remaining_deltas = [d for idx, d in enumerate(deltas) if idx != skip_idx]
                        rem_matches = [d for d in remaining_deltas if min_band <= d <= max_band]
                        rem_ratio = len(rem_matches) / len(remaining_deltas)
                        if rem_ratio >= 0.80:
                            tightness_std = (
                                statistics.stdev(rem_matches) if len(rem_matches) > 1 else 0.0
                            )
                            fits.append((freq, rem_ratio, True, tightness_std, tol))

            # Step 6: Compute output fields and confidence
            if fits:
                # Pick cadence with smallest standard deviation of deltas (tightest fit)
                fits.sort(key=lambda item: (item[3], -item[1]))
                best_freq, best_ratio, is_skipped, _tightness, tol = fits[0]

                # Heuristic confidence formula:
                # 0.5 * match_ratio + 0.3 * (1 - cv / threshold) + 0.2 * (1 - min(std / tol, 1.0))
                cv_score = max(0.0, 1.0 - (amount_cv / self.amount_cv_threshold))
                std_score = max(0.0, 1.0 - min(interval_std_days / tol, 1.0))
                base_confidence = (0.5 * best_ratio) + (0.3 * cv_score) + (0.2 * std_score)
                base_confidence = min(1.0, max(0.0, base_confidence))

                # Apply discount penalty if pattern required a skipped-interval exception
                if is_skipped:
                    confidence = round(max(0.50, base_confidence * 0.80), 2)
                else:
                    confidence = round(base_confidence, 2)

                is_irregular = False
                next_expected_date = end_date + timedelta(days=round(mean_interval_days))
            else:
                # Irregular cadence fallback (deltas do not conform to any standard band)
                best_freq = Frequency.MONTHLY
                confidence = 0.0
                is_irregular = True
                next_expected_date = end_date + timedelta(days=round(mean_interval_days))

            amount_mean_decimal = Decimal(str(round(amount_mean_float, 2)))
            cluster_match = CadenceMatch(
                merchant=merchant,
                frequency=best_freq,
                confidence=confidence,
                mean_interval_days=round(mean_interval_days, 2),
                interval_std_days=round(interval_std_days, 2),
                transaction_ids=tx_ids,
                start_date=start_date,
                end_date=end_date,
                next_expected_date=next_expected_date,
                amount_mean=amount_mean_decimal,
                amount_cv=round(amount_cv, 4),
                is_irregular=is_irregular,
            )
            clusters.append(cluster_match)

        return ClusterResult(clusters=clusters, rejected_clusters=rejected_clusters)
