"""Unit tests for the fuzzy brand matching layer (Task 2.5)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from rapidfuzz import fuzz

from src.cleaners.narration_cleaner import PaymentChannel
from src.entity_resolution import (
    CanonicalMerchant,
    FuzzyMatcher,
    FuzzyMatchResult,
)


class TestFuzzyMatcherCore:
    """Core fuzzy matching tests covering exact, OCR, POS, and near-miss scenarios."""

    @pytest.fixture
    def matcher(self) -> FuzzyMatcher:
        """Default FuzzyMatcher with canonical aliases and threshold 80.0."""
        return FuzzyMatcher()

    def test_exact_match_via_fuzzy(self, matcher: FuzzyMatcher) -> None:
        result = matcher.match("SWIGGY")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.score == 100.0
        assert result.matched_alias == "SWIGGY"
        assert result.resolved_from == "fuzzy"
        assert result.is_match is True

    def test_ocr_garble_truncation(self, matcher: FuzzyMatcher) -> None:
        # "SWIGG" is an OCR or character drop of "SWIGGY"
        result = matcher.match("SWIGG")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.score >= 80.0
        assert result.resolved_from == "fuzzy"
        assert result.is_match is True

    def test_ocr_garble_digit_substitution(self, matcher: FuzzyMatcher) -> None:
        # "ZOMAT0" uses zero for letter O
        result = matcher.match("ZOMAT0")
        assert result.merchant == CanonicalMerchant.ZOMATO
        assert result.score >= 80.0
        assert result.resolved_from == "fuzzy"
        assert result.is_match is True

    def test_truncated_pos_descriptor(self, matcher: FuzzyMatcher) -> None:
        # "AMZN MKTP US" closely matches "AMZN MKTP"
        result = matcher.match("AMZN MKTP US")
        assert result.merchant == CanonicalMerchant.AMAZON
        assert result.score >= 80.0
        assert result.matched_alias == "AMZN MKTP"
        assert result.resolved_from == "fuzzy"
        assert result.is_match is True

    def test_pos_with_card_noise_and_channel(self, matcher: FuzzyMatcher) -> None:
        raw = "POS DEBIT VISA DDA 0423 AMZN MKTP US*Z34H9K2L0"
        result = matcher.match(raw, channel=PaymentChannel.POS)
        assert result.merchant == CanonicalMerchant.AMAZON
        assert result.score >= 80.0
        assert result.resolved_from == "fuzzy"
        assert result.is_match is True

    def test_near_miss_rejection_big_bazaar(self, matcher: FuzzyMatcher) -> None:
        # "BIG BAZAAR" is a distinct retail chain that should NOT match BIGBASKET
        result = matcher.match("BIG BAZAAR")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score < 80.0
        assert result.matched_alias is None
        assert result.resolved_from == "none"
        assert result.is_match is False

    def test_short_string_near_miss_olx(self, matcher: FuzzyMatcher) -> None:
        # "OLX" should not match "OLA" or "OLACABS" above 80
        result = matcher.match("OLX")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score < 80.0
        assert result.resolved_from == "none"
        assert result.is_match is False

    def test_aggregator_settlement_match(self, matcher: FuzzyMatcher) -> None:
        # Match aggregator alias without asserting is_aggregator on FuzzyMatchResult
        result = matcher.match("PAYTMQR")
        assert result.merchant == CanonicalMerchant.PAYTM
        assert result.score >= 80.0
        assert result.resolved_from == "fuzzy"
        assert result.is_match is True


class TestEmptyAndMalformedInputs:
    """Tests handling None, empty, whitespace, and non-alphanumeric strings."""

    @pytest.fixture
    def matcher(self) -> FuzzyMatcher:
        return FuzzyMatcher()

    def test_none_input(self, matcher: FuzzyMatcher) -> None:
        result = matcher.match(None)
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score == 0.0
        assert result.matched_alias is None
        assert result.resolved_from == "none"
        assert result.is_match is False

    def test_empty_string(self, matcher: FuzzyMatcher) -> None:
        result = matcher.match("")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score == 0.0
        assert result.resolved_from == "none"
        assert result.is_match is False

    def test_whitespace_string(self, matcher: FuzzyMatcher) -> None:
        result = matcher.match("     ")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score == 0.0
        assert result.resolved_from == "none"
        assert result.is_match is False

    def test_symbols_only_string(self, matcher: FuzzyMatcher) -> None:
        result = matcher.match("****////----")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score == 0.0
        assert result.resolved_from == "none"
        assert result.is_match is False


class TestThresholdAndScorerConfiguration:
    """Tests threshold tuning, custom scorers, and constructor validations."""

    def test_strict_threshold_rejects_ocr_noise(self) -> None:
        # With threshold 95.0, "SWIGG" (~90.9 score against "SWIGGY") is rejected
        strict_matcher = FuzzyMatcher(threshold=95.0)
        result = strict_matcher.match("SWIGG")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.score < 95.0
        assert result.resolved_from == "none"
        assert result.is_match is False

    def test_strict_threshold_accepts_exact(self) -> None:
        strict_matcher = FuzzyMatcher(threshold=95.0)
        result = strict_matcher.match("SWIGGY")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.score == 100.0
        assert result.is_match is True

    def test_custom_scorer(self) -> None:
        # Using token_sort_ratio directly as custom scorer
        custom_matcher = FuzzyMatcher(scorer=fuzz.token_sort_ratio)
        result = custom_matcher.match("INSTAMART SWIGGY")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.score >= 80.0
        assert result.is_match is True

    def test_empty_aliases_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="FuzzyMatcher requires at least one alias"):
            FuzzyMatcher(aliases={})

    def test_invalid_threshold_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match=r"Threshold must be between 0\.0 and 100\.0"):
            FuzzyMatcher(threshold=-1.0)
        with pytest.raises(ValueError, match=r"Threshold must be between 0\.0 and 100\.0"):
            FuzzyMatcher(threshold=101.0)

    def test_duplicate_conflicting_aliases_raises_value_error(self) -> None:
        conflicting = {
            "X": CanonicalMerchant.SWIGGY,
            "x": CanonicalMerchant.ZOMATO,
        }
        with pytest.raises(ValueError, match="Conflicting duplicate alias"):
            FuzzyMatcher(aliases=conflicting)

    def test_duplicate_consistent_aliases_allowed(self) -> None:
        # Case variation mapping to the same merchant should be cleanly deduplicated,
        # and blank/empty keys ignored
        consistent = {
            "SWIGGY": CanonicalMerchant.SWIGGY,
            "swiggy": CanonicalMerchant.SWIGGY,
            "   ": CanonicalMerchant.SWIGGY,
        }
        matcher = FuzzyMatcher(aliases=consistent)
        result = matcher.match("SWIGGY")
        assert result.merchant == CanonicalMerchant.SWIGGY

    def test_non_alphanumeric_aliases_raises_value_error(self) -> None:
        # If all aliases collapse to empty strings during default_process
        with pytest.raises(ValueError, match="at least one non-empty alphanumeric alias"):
            FuzzyMatcher(aliases={"***": CanonicalMerchant.SWIGGY})


class TestResultImmutabilityAndSchema:
    """Tests ensuring FuzzyMatchResult is immutable and strictly typed."""

    def test_result_immutability(self) -> None:
        matcher = FuzzyMatcher()
        result = matcher.match("SWIGGY")
        with pytest.raises(ValidationError):
            result.score = 50.0

    def test_result_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            FuzzyMatchResult(
                merchant=CanonicalMerchant.SWIGGY,
                score=100.0,
                matched_alias="SWIGGY",
                resolved_from="fuzzy",
                extra_field="not_allowed",  # type: ignore[call-arg]
            )
