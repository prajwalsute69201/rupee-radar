"""Unit tests for Tier 3 LocalSemanticClassifier using sentence embeddings.

All tests are marked `@pytest.mark.slow` because loading model weights and computing
neural embeddings is resource-intensive compared to deterministic string rules.
"""

from __future__ import annotations

import pytest

from src.categorizers.local_embedding import (
    LocalSemanticClassifier,
    SemanticMatchResult,
)
from src.models.transaction import TransactionCategory


@pytest.fixture(scope="session")
def classifier() -> LocalSemanticClassifier:
    """Session-scoped fixture to avoid repeatedly loading model weights across tests."""
    return LocalSemanticClassifier(similarity_threshold=0.45)


# ==============================================================================
# Semantic Similarity Matching Tests
# ==============================================================================


@pytest.mark.slow
def test_semantic_match_utilities(classifier: LocalSemanticClassifier) -> None:
    """Verify semantic classification of a cellular recharge transaction."""
    result = classifier.classify("mobile recharge payment")

    assert isinstance(result, SemanticMatchResult)
    assert result.category == TransactionCategory.UTILITIES
    assert result.confidence >= 0.5
    assert result.matched_anchor is not None
    assert "recharge" in result.matched_anchor.lower()
    assert result.tier == 3
    assert result.is_confident is True


@pytest.mark.slow
def test_semantic_match_transport(classifier: LocalSemanticClassifier) -> None:
    """Verify semantic classification of fuel/petrol payment."""
    result = classifier.classify("fuel petrol diesel purchase")

    assert result.category == TransactionCategory.TRANSPORT
    assert result.confidence >= 0.5
    assert result.matched_anchor is not None
    assert result.tier == 3
    assert result.is_confident is True


@pytest.mark.slow
def test_no_match_random_text(classifier: LocalSemanticClassifier) -> None:
    """Verify that random ungrounded text falls below threshold to OTHER."""
    result = classifier.classify("random unknown merchant xyz")

    assert result.category == TransactionCategory.OTHER
    assert result.confidence == 0.0
    assert result.matched_anchor is None
    assert result.similarity == 0.0
    assert result.is_confident is False


# ==============================================================================
# Edge Cases & Empty Inputs
# ==============================================================================


@pytest.mark.slow
def test_empty_input(classifier: LocalSemanticClassifier) -> None:
    """Verify that empty strings and whitespace-only descriptions return OTHER safely."""
    res_empty = classifier.classify("")
    assert res_empty.category == TransactionCategory.OTHER
    assert res_empty.confidence == 0.0
    assert res_empty.matched_anchor is None

    res_space = classifier.classify("   \t\n  ")
    assert res_space.category == TransactionCategory.OTHER
    assert res_space.confidence == 0.0
    assert res_space.matched_anchor is None


@pytest.mark.slow
def test_short_input(classifier: LocalSemanticClassifier) -> None:
    """Verify that opaque short codes do not produce confident semantic classifications."""
    result = classifier.classify("UPI")
    # Short isolated acronyms lack sufficient semantic context for high confidence
    assert result.category == TransactionCategory.OTHER or not result.is_confident


# ==============================================================================
# Custom Anchors & Parameter Tuning
# ==============================================================================


@pytest.mark.slow
def test_custom_anchors_injection() -> None:
    """Verify that injecting custom anchor sets isolates semantic classification."""
    custom_anchors = {
        TransactionCategory.DINING: ["pizza burger meal"],
    }
    custom_classifier = LocalSemanticClassifier(
        similarity_threshold=0.45,
        anchors=custom_anchors,
    )
    assert custom_classifier.anchor_count == 1

    res = custom_classifier.classify("pizza order")
    assert res.category == TransactionCategory.DINING
    assert res.matched_anchor == "pizza burger meal"
    assert res.similarity > 0.45


@pytest.mark.slow
def test_threshold_behavior() -> None:
    """Verify that setting an artificially high threshold rejects moderate matches."""
    strict_classifier = LocalSemanticClassifier(similarity_threshold=0.98)
    res = strict_classifier.classify("mobile recharge payment")

    # Even a relevant phrase will score around 0.7-0.85, below 0.98
    assert res.category == TransactionCategory.OTHER
    assert res.confidence == 0.0
    assert res.matched_anchor is None


# ==============================================================================
# Caching & Model Diagnostics
# ==============================================================================


@pytest.mark.slow
def test_cache_behavior(classifier: LocalSemanticClassifier) -> None:
    """Verify that repeated identical classifications hit the internal LRU cache."""
    query = "diagnostic lab test blood report"
    info_before = classifier._classify_cached.cache_info()

    _ = classifier.classify(query)
    _ = classifier.classify(query)

    info_after = classifier._classify_cached.cache_info()
    assert info_after.hits > info_before.hits
