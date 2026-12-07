"""Unit tests for cascading hybrid router (Task 3.6)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from src.categorizers.dictionary_lookup import DictionaryLookup, MerchantMatch
from src.categorizers.hybrid_router import (
    CategorizationOutcome,
    HybridRouter,
    RouterConfig,
)
from src.categorizers.llm_fallback import LLMCategorizationResult, LLMFallbackCategorizer
from src.categorizers.local_embedding import LocalSemanticClassifier, SemanticMatchResult
from src.categorizers.rules_engine import CategorizationResult, CategoryRuleEngine
from src.cleaners.narration_cleaner import PaymentChannel
from src.entity_resolution.aliases import CanonicalMerchant
from src.models.transaction import TransactionCategory


class StubRuleEngine(CategoryRuleEngine):
    """Stub implementation of Tier 1 CategoryRuleEngine for deterministic testing."""

    def __init__(self, result: CategorizationResult) -> None:
        self.result = result
        self.call_count = 0
        self.last_call: dict[str, Any] = {}

    def categorize(
        self,
        description: str,
        *,
        channel: PaymentChannel | None = None,
        amount: Decimal | None = None,
    ) -> CategorizationResult:
        self.call_count += 1
        self.last_call = {"description": description, "channel": channel, "amount": amount}
        return self.result


class StubDictionaryLookup(DictionaryLookup):
    """Stub implementation of Tier 2 DictionaryLookup for deterministic testing."""

    def __init__(self, result: MerchantMatch) -> None:
        self.result = result
        self.call_count = 0
        self.last_call: dict[str, Any] = {}

    def lookup(
        self,
        *,
        raw: str | None = None,
        vpa: str | None = None,
    ) -> MerchantMatch:
        self.call_count += 1
        self.last_call = {"raw": raw, "vpa": vpa}
        return self.result


class StubSemanticClassifier(LocalSemanticClassifier):
    """Stub implementation of Tier 3 LocalSemanticClassifier for deterministic testing."""

    def __init__(self, result: SemanticMatchResult) -> None:
        self.result = result
        self.call_count = 0
        self.last_call: dict[str, Any] = {}

    def classify(self, description: str) -> SemanticMatchResult:
        self.call_count += 1
        self.last_call = {"description": description}
        return self.result


class StubLLMFallback(LLMFallbackCategorizer):
    """Stub implementation of Tier 4 LLMFallbackCategorizer for deterministic testing."""

    def __init__(self, result: LLMCategorizationResult) -> None:
        self.result = result
        self.call_count = 0
        self.last_call: dict[str, Any] = {}

    def categorize(
        self,
        description: str,
        *,
        channel: PaymentChannel | None = None,
    ) -> LLMCategorizationResult:
        self.call_count += 1
        self.last_call = {"description": description, "channel": channel}
        return self.result


# Default fallback results for stub tiers
def _unmatched_t1() -> CategorizationResult:
    return CategorizationResult(
        category=TransactionCategory.OTHER,
        confidence=0.1,
        matched_rule="other_catchall",
        tier=1,
    )


def _unmatched_t2() -> MerchantMatch:
    return MerchantMatch(
        merchant=CanonicalMerchant.UNKNOWN,
        category=TransactionCategory.OTHER,
        confidence=0.0,
        matched_via="none",
        is_aggregator=False,
        matched_token=None,
    )


def _unmatched_t3() -> SemanticMatchResult:
    return SemanticMatchResult(
        category=TransactionCategory.OTHER,
        confidence=0.2,
        matched_anchor=None,
        similarity=0.2,
        tier=3,
    )


def _unmatched_t4() -> LLMCategorizationResult:
    return LLMCategorizationResult(
        category=TransactionCategory.OTHER,
        confidence=0.3,
        reasoning="Ambiguous transaction narration",
        tier=4,
        redacted_tokens=[],
        raw_sanitized_prompt="",
    )


def test_tier1_short_circuit() -> None:
    """Tier 1 confident match (>= 0.8) short-circuits without calling Tiers 2, 3, or 4."""
    t1 = StubRuleEngine(
        CategorizationResult(
            category=TransactionCategory.DINING,
            confidence=0.9,
            matched_rule="swiggy_rule",
            tier=1,
        )
    )
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("SWIGGY BANGALORE ORDER #1234")

    assert outcome.tier == 1
    assert outcome.category == TransactionCategory.DINING
    assert outcome.confidence == 0.9
    assert outcome.matched_rule == "swiggy_rule"
    assert outcome.needs_manual_review is False
    assert outcome.is_resolved is True
    assert outcome.reasoning is None

    assert t1.call_count == 1
    assert t2.call_count == 0
    assert t3.call_count == 0
    assert t4.call_count == 0


def test_tier1_low_confidence_escalates_to_tier2() -> None:
    """Tier 1 low confidence (0.1) falls through; Tier 2 VPA match (0.95) short-circuits."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(
        MerchantMatch(
            merchant=CanonicalMerchant.SWIGGY,
            category=TransactionCategory.DINING,
            confidence=0.95,
            matched_via="vpa",
            is_aggregator=False,
            matched_token="SWIGGY",
        )
    )
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("UPI/ORDER/PAYMENT", vpa="swiggy@okaxis")

    assert outcome.tier == 2
    assert outcome.category == TransactionCategory.DINING
    assert outcome.confidence == 0.95
    assert outcome.matched_rule == f"tier2:{CanonicalMerchant.SWIGGY.value}"
    assert outcome.needs_manual_review is False
    assert outcome.is_resolved is True

    assert t1.call_count == 1
    assert t2.call_count == 1
    assert t3.call_count == 0
    assert t4.call_count == 0


def test_tier2_aggregator_guard_halts_cascade() -> None:
    """Tier 2 aggregator match halts cascade immediately and requests manual review."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(
        MerchantMatch(
            merchant=CanonicalMerchant.PAYTM,
            category=TransactionCategory.OTHER,
            confidence=0.85,
            matched_via="alias",
            is_aggregator=True,
            matched_token="PAYTM",
        )
    )
    t3 = StubSemanticClassifier(
        SemanticMatchResult(
            category=TransactionCategory.DINING,
            confidence=0.9,
            matched_anchor="food delivery order",
            similarity=0.9,
            tier=3,
        )
    )
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("PAYTM QR PAYMENT")

    assert outcome.tier == 2
    assert outcome.category == TransactionCategory.OTHER
    assert outcome.confidence == 0.0
    assert outcome.matched_rule == f"aggregator:{CanonicalMerchant.PAYTM.value}"
    assert outcome.needs_manual_review is True
    assert outcome.is_resolved is False

    assert t1.call_count == 1
    assert t2.call_count == 1
    assert t3.call_count == 0
    assert t4.call_count == 0


def test_tier2_low_confidence_alias_escalates_to_tier3() -> None:
    """Tier 2 alias substring match (0.70 < 0.85) does not short-circuit; Tier 3 succeeds."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(
        MerchantMatch(
            merchant=CanonicalMerchant.AMAZON,
            category=TransactionCategory.SHOPPING,
            confidence=0.70,  # Below tier2_min_confidence (0.85)
            matched_via="alias",
            is_aggregator=False,
            matched_token="AMZN",
        )
    )
    t3 = StubSemanticClassifier(
        SemanticMatchResult(
            category=TransactionCategory.SHOPPING,
            confidence=0.75,
            matched_anchor="online shopping purchase",
            similarity=0.8,
            tier=3,
        )
    )
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("AMZN RETAIL INDIA MARKETPLACE")

    assert outcome.tier == 3
    assert outcome.category == TransactionCategory.SHOPPING
    assert outcome.confidence == 0.75
    assert outcome.matched_rule == "tier3:online shopping purchase"
    assert outcome.needs_manual_review is False
    assert outcome.is_resolved is True

    assert t1.call_count == 1
    assert t2.call_count == 1
    assert t3.call_count == 1
    assert t4.call_count == 0


def test_tier3_skipped_when_none() -> None:
    """When Tier 3 is None (e.g. offline model download failure), router skips directly to Tier 4."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t4 = StubLLMFallback(
        LLMCategorizationResult(
            category=TransactionCategory.TRANSPORT,
            confidence=0.88,
            reasoning="Payment for interstate toll booth",
            tier=4,
            redacted_tokens=[],
            raw_sanitized_prompt="",
        )
    )

    router = HybridRouter(t1, t2, semantic_classifier=None, llm_fallback=t4)
    outcome = router.categorize("FASTAG TOLL PLAZA CHARGES")

    assert outcome.tier == 4
    assert outcome.category == TransactionCategory.TRANSPORT
    assert outcome.confidence == 0.88
    assert outcome.matched_rule == "tier4:llm"
    assert outcome.needs_manual_review is False
    assert outcome.reasoning == "Payment for interstate toll booth"

    assert t1.call_count == 1
    assert t2.call_count == 1
    assert t4.call_count == 1


def test_tier4_disabled_by_config() -> None:
    """When tier4_enabled=False in RouterConfig, Tier 4 is never invoked and manual review is flagged."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(
        LLMCategorizationResult(
            category=TransactionCategory.DINING,
            confidence=0.95,
            reasoning="Food payment",
            tier=4,
            redacted_tokens=[],
            raw_sanitized_prompt="",
        )
    )

    config = RouterConfig(tier4_enabled=False)
    router = HybridRouter(t1, t2, t3, t4, config=config)
    outcome = router.categorize("UNKNOWN MYSTERY PAYMENT 1234")

    assert outcome.tier == 0
    assert outcome.category == TransactionCategory.OTHER
    assert outcome.confidence == 0.0
    assert outcome.matched_rule is None
    assert outcome.needs_manual_review is True
    assert outcome.is_resolved is False

    assert t1.call_count == 1
    assert t2.call_count == 1
    assert t3.call_count == 1
    assert t4.call_count == 0


def test_tier4_skipped_for_short_description() -> None:
    """Descriptions with length < min_description_length_for_llm skip Tier 4 to save costs."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(
        LLMCategorizationResult(
            category=TransactionCategory.OTHER,
            confidence=0.9,
            reasoning="Short text",
            tier=4,
            redacted_tokens=[],
            raw_sanitized_prompt="",
        )
    )

    router = HybridRouter(t1, t2, t3, t4)
    # len("TXN 123") == 7, default min length is 10
    outcome = router.categorize("TXN 123")

    assert outcome.tier == 0
    assert outcome.category == TransactionCategory.OTHER
    assert outcome.confidence == 0.0
    assert outcome.needs_manual_review is True
    assert t4.call_count == 0


def test_all_tiers_fail_exhausted() -> None:
    """When all tiers return unconfident results, router returns tier 0 with needs_manual_review=True."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("UNRECOGNIZABLE TRANSACTION OPAQUE DATA 9999")

    assert outcome.tier == 0
    assert outcome.category == TransactionCategory.OTHER
    assert outcome.confidence == 0.0
    assert outcome.matched_rule is None
    assert outcome.needs_manual_review is True
    assert outcome.is_resolved is False

    assert t1.call_count == 1
    assert t2.call_count == 1
    assert t3.call_count == 1
    assert t4.call_count == 1


def test_empty_description_immediate_rejection() -> None:
    """Empty or whitespace-only description with no VPA rejects immediately at Tier 0."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)

    outcome_empty = router.categorize("")
    assert outcome_empty.tier == 0
    assert outcome_empty.category == TransactionCategory.OTHER
    assert outcome_empty.confidence == 0.0
    assert outcome_empty.needs_manual_review is True

    outcome_whitespace = router.categorize("   \n\t  ")
    assert outcome_whitespace.tier == 0
    assert outcome_whitespace.needs_manual_review is True

    assert t1.call_count == 0
    assert t2.call_count == 0
    assert t3.call_count == 0
    assert t4.call_count == 0


def test_empty_description_with_valid_vpa_resolves_tier2() -> None:
    """Empty description with valid VPA attempts Tier 2 and short-circuits on match."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(
        MerchantMatch(
            merchant=CanonicalMerchant.ZOMATO,
            category=TransactionCategory.DINING,
            confidence=0.95,
            matched_via="vpa",
            is_aggregator=False,
            matched_token="ZOMATO",
        )
    )
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("", vpa="zomato@paytm")

    assert outcome.tier == 2
    assert outcome.category == TransactionCategory.DINING
    assert outcome.confidence == 0.95
    assert outcome.matched_rule == f"tier2:{CanonicalMerchant.ZOMATO.value}"
    assert outcome.needs_manual_review is False

    assert t1.call_count == 0  # Tier 1 skipped because description is empty
    assert t2.call_count == 1
    assert t3.call_count == 0
    assert t4.call_count == 0


def test_empty_description_with_unresolved_vpa() -> None:
    """Empty description with unresolved VPA fails through to Tier 0 without calling Tiers 3/4."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())
    t4 = StubLLMFallback(_unmatched_t4())

    router = HybridRouter(t1, t2, t3, t4)
    outcome = router.categorize("", vpa="unknown.person@okaxis")

    assert outcome.tier == 0
    assert outcome.category == TransactionCategory.OTHER
    assert outcome.confidence == 0.0
    assert outcome.needs_manual_review is True

    assert t1.call_count == 0
    assert t2.call_count == 1
    assert t3.call_count == 0
    assert t4.call_count == 0


def test_llm_fallback_none_returns_manual_review() -> None:
    """When llm_fallback is None (e.g. no GEMINI_API_KEY), router returns manual review gracefully."""
    t1 = StubRuleEngine(_unmatched_t1())
    t2 = StubDictionaryLookup(_unmatched_t2())
    t3 = StubSemanticClassifier(_unmatched_t3())

    router = HybridRouter(t1, t2, t3, llm_fallback=None)
    outcome = router.categorize("UNRESOLVED MYSTERY TRANSACTION")

    assert outcome.tier == 0
    assert outcome.category == TransactionCategory.OTHER
    assert outcome.confidence == 0.0
    assert outcome.needs_manual_review is True


def test_is_resolved_property_evaluation() -> None:
    """CategorizationOutcome.is_resolved requires tier > 0 and confidence >= 0.5."""
    assert (
        CategorizationOutcome(
            category=TransactionCategory.DINING,
            confidence=0.5,
            tier=1,
        ).is_resolved
        is True
    )

    assert (
        CategorizationOutcome(
            category=TransactionCategory.DINING,
            confidence=0.49,
            tier=1,
        ).is_resolved
        is False
    )

    assert (
        CategorizationOutcome(
            category=TransactionCategory.OTHER,
            confidence=0.8,
            tier=0,
        ).is_resolved
        is False
    )
