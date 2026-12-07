"""Unit tests for temporal cadence clustering and recurrence frequency classification."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.analytics.cadence_clusterer import (
    CadenceClusterer,
    CadenceMatch,
    ClusterResult,
)
from src.analytics.recurring_detector import MandateRail, MandateSignal
from src.models.recurring import Frequency
from src.models.transaction import Transaction, TransactionCategory


def _create_txn(
    txn_id: str,
    txn_date: date,
    amount: Decimal = Decimal("-499.00"),
    merchant: str = "NETFLIX",
    description: str = "NACH DR NETFLIX",
) -> Transaction:
    """Helper to create canonical Transaction instances."""
    return Transaction(
        id=txn_id,
        date=txn_date,
        amount=amount,
        description=description,
        category=TransactionCategory.ENTERTAINMENT,
        merchant=merchant,
    )


def _create_signal(
    counterparty: str = "NETFLIX",
    rail: MandateRail = MandateRail.NACH,
    confidence: float = 0.95,
) -> MandateSignal:
    """Helper to create MandateSignal instances."""
    return MandateSignal(
        rail=rail,
        confidence=confidence,
        matched_keyword="NACH DR",
        counterparty=counterparty,
        is_recurring_evidence=True,
    )


class TestCadenceModels:
    """Test CadenceMatch and ClusterResult model constraints and property behaviors."""

    def test_cadence_match_is_viable_property(self) -> None:
        viable_match = CadenceMatch(
            merchant="NETFLIX",
            frequency=Frequency.MONTHLY,
            confidence=0.85,
            mean_interval_days=30.0,
            interval_std_days=1.5,
            transaction_ids=["tx1", "tx2", "tx3"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 3, 1),
            next_expected_date=date(2024, 3, 31),
            amount_mean=Decimal("499.00"),
            amount_cv=0.01,
            is_irregular=False,
        )
        assert viable_match.is_viable is True

        irregular_match = viable_match.model_copy(update={"is_irregular": True})
        assert irregular_match.is_viable is False

        low_conf_match = viable_match.model_copy(update={"confidence": 0.45})
        assert low_conf_match.is_viable is False

    def test_models_are_frozen(self) -> None:
        match = CadenceMatch(
            merchant="NETFLIX",
            frequency=Frequency.MONTHLY,
            confidence=0.85,
            mean_interval_days=30.0,
            interval_std_days=1.5,
            transaction_ids=["tx1", "tx2", "tx3"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 3, 1),
            next_expected_date=date(2024, 3, 31),
            amount_mean=Decimal("499.00"),
            amount_cv=0.01,
            is_irregular=False,
        )
        with pytest.raises(ValidationError):
            match.confidence = 0.90  # type: ignore[misc]

        res = ClusterResult(clusters=[match], rejected_clusters=0)
        with pytest.raises(ValidationError):
            res.rejected_clusters = 5  # type: ignore[misc]


class TestCadenceClusterer:
    """Unit tests covering all cadence clustering requirements, thresholds, and edge cases."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match="min_occurrences must be at least 2"):
            CadenceClusterer(min_occurrences=1)

    def test_empty_input(self) -> None:
        clusterer = CadenceClusterer()
        result = clusterer.cluster([])
        assert result.clusters == []
        assert result.rejected_clusters == 0

    def test_monthly_stable(self) -> None:
        """Monthly stable: 3 transactions on Jan 1, Feb 1, Mar 1 (deltas 31, 28) -> MONTHLY, confidence >= 0.7, is_viable=True."""
        txns = [
            _create_txn("tx1", date(2024, 1, 1)),
            _create_txn("tx2", date(2024, 2, 1)),
            _create_txn("tx3", date(2024, 3, 1)),
        ]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        assert result.rejected_clusters == 0

        cluster = result.clusters[0]
        assert cluster.merchant == "NETFLIX"
        assert cluster.frequency == Frequency.MONTHLY
        assert cluster.confidence >= 0.70
        assert cluster.is_viable is True
        assert cluster.is_irregular is False
        assert cluster.amount_mean == Decimal("499.00")
        assert cluster.next_expected_date == date(2024, 3, 31)

    def test_weekly_stable(self) -> None:
        """Weekly stable: 4 transactions 7 days apart -> WEEKLY, confidence >= 0.7."""
        start = date(2024, 5, 1)
        txns = [_create_txn(f"tx{i}", start + timedelta(days=7 * i)) for i in range(4)]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        cluster = result.clusters[0]
        assert cluster.frequency == Frequency.WEEKLY
        assert cluster.confidence >= 0.70
        assert cluster.is_viable is True
        assert cluster.mean_interval_days == 7.0

    def test_quarterly(self) -> None:
        """Quarterly: 3 transactions ~91 days apart -> QUARTERLY."""
        txns = [
            _create_txn("tx1", date(2024, 1, 1)),
            _create_txn("tx2", date(2024, 4, 1)),  # +91 days (leap year)
            _create_txn("tx3", date(2024, 7, 1)),  # +91 days
        ]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        cluster = result.clusters[0]
        assert cluster.frequency == Frequency.QUARTERLY
        assert cluster.confidence >= 0.70
        assert cluster.is_viable is True

    def test_yearly(self) -> None:
        """Yearly: 3 transactions ~365 days apart -> YEARLY."""
        txns = [
            _create_txn("tx1", date(2022, 1, 15)),
            _create_txn("tx2", date(2023, 1, 15)),
            _create_txn("tx3", date(2024, 1, 15)),
        ]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        cluster = result.clusters[0]
        assert cluster.frequency == Frequency.YEARLY
        assert cluster.confidence >= 0.70
        assert cluster.is_viable is True

    def test_below_min_occurrences(self) -> None:
        """Below min occurrences: 2 transactions -> rejected_clusters=1, no clusters."""
        txns = [
            _create_txn("tx1", date(2024, 1, 1)),
            _create_txn("tx2", date(2024, 2, 1)),
        ]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer(min_occurrences=3)
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 0
        assert result.rejected_clusters == 1

    def test_amount_unstable(self) -> None:
        """Amount unstable: 3 transactions with amounts 100, 200, 500 -> rejected (CV > 0.20)."""
        txns = [
            _create_txn("tx1", date(2024, 1, 1), amount=Decimal("-100.00")),
            _create_txn("tx2", date(2024, 2, 1), amount=Decimal("-200.00")),
            _create_txn("tx3", date(2024, 3, 1), amount=Decimal("-500.00")),
        ]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer(amount_cv_threshold=0.20)
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 0
        assert result.rejected_clusters == 1

    def test_irregular_cadence(self) -> None:
        """Irregular cadence: deltas 10, 25, 40 -> is_irregular=True, no viable cadence."""
        d0 = date(2024, 1, 1)
        # deltas: 10, 25, 40
        txns = [
            _create_txn("tx0", d0),
            _create_txn("tx1", d0 + timedelta(days=10)),
            _create_txn("tx2", d0 + timedelta(days=35)),
            _create_txn("tx3", d0 + timedelta(days=75)),
        ]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        cluster = result.clusters[0]
        assert cluster.is_irregular is True
        assert cluster.is_viable is False
        assert cluster.confidence == 0.0

    def test_skipped_interval_exception(self) -> None:
        """Skipped interval: deltas 30, 31, 60, 30, 31 -> MONTHLY accepted with reduced confidence."""
        # 6 transactions producing deltas: [30, 31, 60, 30, 31]
        dates_list = [
            date(2024, 1, 1),
            date(2024, 1, 31),  # +30
            date(2024, 3, 2),  # +31
            date(2024, 5, 1),  # +60 (skipped month)
            date(2024, 5, 31),  # +30
            date(2024, 7, 1),  # +31
        ]
        txns = [_create_txn(f"tx{i}", d) for i, d in enumerate(dates_list)]
        signals = [_create_signal() for _ in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        cluster = result.clusters[0]
        assert cluster.frequency == Frequency.MONTHLY
        assert cluster.is_irregular is False
        assert cluster.is_viable is True
        # Confidence is reduced due to penalty, but still viable
        assert 0.50 <= cluster.confidence < 0.90

    def test_tightest_fit_selection(self) -> None:
        """Tightest fit: deltas with one cadence dominating -> picks cadence with smallest std."""
        # 5 deltas: 7, 7, 7, 7, 14 (weekly dominates with 80% matches, std=0)
        start = date(2024, 1, 1)
        cur = start
        txns = [_create_txn("tx0", cur)]
        for i, d in enumerate([7, 7, 7, 7, 14], 1):
            cur += timedelta(days=d)
            txns.append(_create_txn(f"tx{i}", cur))

        signals = [_create_signal() for _ in txns]
        clusterer = CadenceClusterer()
        result = clusterer.cluster(signals, txns)

        assert len(result.clusters) == 1
        cluster = result.clusters[0]
        assert cluster.frequency == Frequency.WEEKLY
        assert cluster.is_viable is True

    def test_prejoined_tuple_input(self) -> None:
        """Accept pre-joined sequence of (MandateSignal, Transaction) tuples."""
        txns = [
            _create_txn("tx1", date(2024, 1, 1)),
            _create_txn("tx2", date(2024, 2, 1)),
            _create_txn("tx3", date(2024, 3, 1)),
        ]
        pairs = [(_create_signal(), t) for t in txns]

        clusterer = CadenceClusterer()
        result = clusterer.cluster(pairs)

        assert len(result.clusters) == 1
        assert result.clusters[0].frequency == Frequency.MONTHLY
