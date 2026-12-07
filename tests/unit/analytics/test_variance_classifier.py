"""Unit tests for variance and fixed-vs-variable recurring payment classification."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.analytics.cadence_clusterer import CadenceMatch
from src.analytics.variance_classifier import (
    VarianceClassifier,
    VarianceProfile,
    VarianceType,
)
from src.models.recurring import Frequency


def _create_match(
    merchant: str = "NETFLIX",
    transaction_ids: list[str] | None = None,
    amount_mean: Decimal = Decimal("499.00"),
    amount_cv: float = 0.0,
) -> CadenceMatch:
    """Helper to build a valid CadenceMatch cluster."""
    tx_ids = transaction_ids if transaction_ids is not None else ["tx1", "tx2", "tx3"]
    return CadenceMatch(
        merchant=merchant,
        frequency=Frequency.MONTHLY,
        confidence=0.90,
        mean_interval_days=30.0,
        interval_std_days=1.0,
        transaction_ids=tx_ids,
        start_date=date(2024, 1, 1),
        end_date=date(2024, 3, 1),
        next_expected_date=date(2024, 4, 1),
        amount_mean=amount_mean,
        amount_cv=amount_cv,
        is_irregular=False,
    )


class TestVarianceProfileModel:
    """Test VarianceProfile model properties, immutability, and prediction bounds."""

    def test_properties_for_fixed(self) -> None:
        profile = VarianceProfile(
            variance_type=VarianceType.FIXED,
            amount_mean=Decimal("499.00"),
            amount_std=Decimal("0.00"),
            amount_cv=0.0,
            amount_min=Decimal("499.00"),
            amount_max=Decimal("499.00"),
            amount_range=None,
            confidence=1.0,
            sample_count=3,
        )
        assert profile.is_predictable is True
        assert profile.suggested_recurring_amount == Decimal("499.00")
        assert profile.prediction_bounds is None

    def test_properties_for_variable(self) -> None:
        profile = VarianceProfile(
            variance_type=VarianceType.VARIABLE,
            amount_mean=Decimal("1000.00"),
            amount_std=Decimal("182.57"),
            amount_cv=0.1826,
            amount_min=Decimal("800.00"),
            amount_max=Decimal("1200.00"),
            amount_range=(Decimal("800.00"), Decimal("1200.00")),
            confidence=0.55,
            sample_count=4,
        )
        assert profile.is_predictable is True
        assert profile.suggested_recurring_amount is None
        assert profile.prediction_bounds == (Decimal("800.00"), Decimal("1200.00"))

    def test_properties_for_irregular(self) -> None:
        profile = VarianceProfile(
            variance_type=VarianceType.IRREGULAR,
            amount_mean=Decimal("400.00"),
            amount_std=Decimal("200.00"),
            amount_cv=0.50,
            amount_min=Decimal("100.00"),
            amount_max=Decimal("800.00"),
            amount_range=None,
            confidence=0.0,
            sample_count=4,
        )
        assert profile.is_predictable is False
        assert profile.suggested_recurring_amount is None
        assert profile.prediction_bounds is None

    def test_model_is_frozen(self) -> None:
        profile = VarianceProfile(
            variance_type=VarianceType.FIXED,
            amount_mean=Decimal("499.00"),
            amount_std=Decimal("0.00"),
            amount_cv=0.0,
            amount_min=Decimal("499.00"),
            amount_max=Decimal("499.00"),
            amount_range=None,
            confidence=1.0,
            sample_count=3,
        )
        with pytest.raises(ValidationError):
            profile.confidence = 0.50  # type: ignore[misc]


class TestVarianceClassifier:
    """Unit tests for fixed vs variable classification, CV boundaries, and confidence scoring."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match="fixed_cv_threshold must be non-negative"):
            VarianceClassifier(fixed_cv_threshold=-0.01)
        with pytest.raises(ValueError, match="variable_cv_threshold cannot be smaller"):
            VarianceClassifier(fixed_cv_threshold=0.10, variable_cv_threshold=0.05)

    def test_fixed(self) -> None:
        """Fixed: amounts [499, 499, 499] -> FIXED, cv=0, confidence=1.0, amount_range=None."""
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3"])
        amounts = [Decimal("499.00"), Decimal("499.00"), Decimal("499.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.FIXED
        assert profile.amount_cv == 0.0
        assert profile.confidence == 1.0
        assert profile.amount_range is None
        assert profile.amount_mean == Decimal("499.00")
        assert profile.amount_min == Decimal("499.00")
        assert profile.amount_max == Decimal("499.00")
        assert profile.is_predictable is True

    def test_fixed_with_noise(self) -> None:
        """Fixed with noise: amounts [499, 500, 498] -> FIXED, cv≈0.002, confidence≈1.0."""
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3"])
        amounts = [Decimal("499.00"), Decimal("500.00"), Decimal("498.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.FIXED
        assert pytest.approx(profile.amount_cv, abs=0.001) == 0.002
        assert profile.confidence >= 0.95
        assert profile.amount_range is None
        assert profile.is_predictable is True

    def test_variable(self) -> None:
        """Variable: amounts [800, 1200, 900, 1100] -> VARIABLE, cv≈0.18, amount_range=(800, 1200), confidence>=0.4."""
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3", "tx4"])
        amounts = [Decimal("800.00"), Decimal("1200.00"), Decimal("900.00"), Decimal("1100.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.VARIABLE
        assert pytest.approx(profile.amount_cv, abs=0.02) == 0.18
        assert profile.amount_range == (Decimal("800.00"), Decimal("1200.00"))
        assert profile.confidence >= 0.40

    def test_irregular(self) -> None:
        """Irregular: amounts [100, 500, 200, 800] -> IRREGULAR, confidence=0.0."""
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3", "tx4"])
        amounts = [Decimal("100.00"), Decimal("500.00"), Decimal("200.00"), Decimal("800.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.IRREGULAR
        assert profile.confidence == 0.0
        assert profile.amount_range is None
        assert profile.is_predictable is False

    def test_single_sample(self) -> None:
        """Single sample: [499] -> IRREGULAR, confidence=0.0."""
        match = _create_match(transaction_ids=["tx1"])
        amounts = [Decimal("499.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.IRREGULAR
        assert profile.confidence == 0.0
        assert profile.sample_count == 1
        assert profile.amount_mean == Decimal("499.00")

    def test_empty_amounts(self) -> None:
        """Empty amounts: [] -> IRREGULAR, no exception."""
        match = _create_match(transaction_ids=[])
        amounts: list[Decimal] = []

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.IRREGULAR
        assert profile.confidence == 0.0
        assert profile.sample_count == 0

    def test_negative_amounts_expenses(self) -> None:
        """Negative amounts (expenses): [-499, -499, -499] -> FIXED (internal abs() normalization)."""
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3"])
        amounts = [Decimal("-499.00"), Decimal("-499.00"), Decimal("-499.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.FIXED
        assert profile.amount_mean == Decimal("499.00")
        assert profile.confidence == 1.0

    def test_boundary_cv(self) -> None:
        """Boundary CV: amounts [100, 105, 95, 100] (cv≈0.05) -> FIXED (inclusive threshold)."""
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3", "tx4"])
        amounts = [Decimal("100.00"), Decimal("105.00"), Decimal("95.00"), Decimal("100.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.FIXED
        assert profile.amount_cv <= 0.05

    def test_sample_count_confidence(self) -> None:
        """Sample count confidence: 3 samples -> base confidence 0.5; 6 samples -> 1.0."""
        classifier = VarianceClassifier()
        assert classifier.compute_base_confidence(3) == 0.5
        assert classifier.compute_base_confidence(6) == 1.0
        assert classifier.compute_base_confidence(12) == 1.0
        assert classifier.compute_base_confidence(0) == 0.0

    def test_data_integrity_mismatch_raises(self) -> None:
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3"])
        # Only 2 amounts passed for 3 IDs
        amounts = [Decimal("499.00"), Decimal("499.00")]

        classifier = VarianceClassifier()
        with pytest.raises(
            ValueError, match=r"Amounts count .* does not match transaction IDs count"
        ):
            classifier.classify(match, amounts)

    def test_zero_mean_amounts(self) -> None:
        match = _create_match(transaction_ids=["tx1", "tx2", "tx3"])
        amounts = [Decimal("0.00"), Decimal("0.00"), Decimal("0.00")]

        classifier = VarianceClassifier()
        profile = classifier.classify(match, amounts)

        assert profile.variance_type == VarianceType.IRREGULAR
        assert profile.confidence == 0.0
        assert profile.amount_mean == Decimal("0.00")

    def test_classify_batch(self) -> None:
        m1 = _create_match(merchant="NETFLIX", transaction_ids=["tx1", "tx2", "tx3"])
        m2 = _create_match(
            merchant="TATA_POWER",
            transaction_ids=["tx4", "tx5", "tx6", "tx7"],
            amount_mean=Decimal("1000.00"),
        )

        amounts_map = {
            "NETFLIX": [Decimal("499.00"), Decimal("499.00"), Decimal("499.00")],
            "TATA_POWER": [
                Decimal("800.00"),
                Decimal("1200.00"),
                Decimal("900.00"),
                Decimal("1100.00"),
            ],
        }

        classifier = VarianceClassifier()
        profiles = classifier.classify_batch([m1, m2], amounts_map)

        assert len(profiles) == 2
        assert profiles[0].variance_type == VarianceType.FIXED
        assert profiles[1].variance_type == VarianceType.VARIABLE
