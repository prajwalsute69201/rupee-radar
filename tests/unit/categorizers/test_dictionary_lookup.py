"""Unit tests for Tier 2 DictionaryLookup and MerchantMatch knowledge graph resolution."""

from __future__ import annotations

import pytest

from src.categorizers.dictionary_lookup import DictionaryLookup, MerchantMatch
from src.categorizers.merchant_graph import MerchantNode
from src.entity_resolution.aliases import CanonicalMerchant
from src.models.transaction import TransactionCategory


@pytest.fixture
def lookup_engine() -> DictionaryLookup:
    """Return a standard DictionaryLookup engine backed by production MERCHANT_GRAPH."""
    return DictionaryLookup()


# ==============================================================================
# VPA Handle Resolution Tests
# ==============================================================================


def test_vpa_resolution_phonepe(lookup_engine: DictionaryLookup) -> None:
    """Verify resolution of standard VPA via PhonePe suffix (@ybl)."""
    match = lookup_engine.lookup(vpa="swiggy@ybl")
    assert isinstance(match, MerchantMatch)
    assert match.merchant == CanonicalMerchant.SWIGGY
    assert match.category == TransactionCategory.DINING
    assert match.matched_via == "vpa"
    assert match.confidence == 0.95
    assert match.is_aggregator is False
    assert match.is_resolved is True
    assert match.matched_token == "SWIGGY"


def test_vpa_resolution_gpay_suffix_ignored(lookup_engine: DictionaryLookup) -> None:
    """Verify that different VPA suffixes (@okaxis, @okhdfcbank) resolve identically."""
    match = lookup_engine.lookup(vpa="swiggy@okaxis")
    assert match.merchant == CanonicalMerchant.SWIGGY
    assert match.category == TransactionCategory.DINING
    assert match.matched_via == "vpa"
    assert match.confidence == 0.95


def test_vpa_resolution_prefix_matching(lookup_engine: DictionaryLookup) -> None:
    """Verify that VPA handles with order IDs or trailing sub-parts match prefix."""
    # swiggy.instamart or swiggyorder
    match = lookup_engine.lookup(vpa="swiggyinstamart123@paytm")
    assert match.merchant == CanonicalMerchant.SWIGGY
    assert match.category == TransactionCategory.DINING
    assert match.matched_via == "vpa"
    assert match.confidence == 0.95


# ==============================================================================
# Raw Narration / Text Alias Resolution Tests
# ==============================================================================


def test_alias_resolution_pos_token(lookup_engine: DictionaryLookup) -> None:
    """Verify that messy POS text resolves via token matching."""
    match = lookup_engine.lookup(raw="POS DEBIT AMZN MKTP US")
    assert match.merchant == CanonicalMerchant.AMAZON
    assert match.category == TransactionCategory.SHOPPING
    assert match.matched_via == "alias"
    assert match.confidence == 0.85
    assert match.is_aggregator is False
    assert match.is_resolved is True


def test_alias_resolution_substring(lookup_engine: DictionaryLookup) -> None:
    """Verify multi-word alias resolution via substring matching when single tokens miss."""
    # "TATA POWER" is a multi-word alias
    match = lookup_engine.lookup(raw="BILLPAY TATA POWER MUMBAI")
    assert match.merchant == CanonicalMerchant.TATA_POWER
    assert match.category == TransactionCategory.UTILITIES
    assert match.matched_via == "alias"
    assert match.confidence == 0.70
    assert match.is_resolved is True


def test_alias_resolution_no_fuzzy_in_tier2(lookup_engine: DictionaryLookup) -> None:
    """Verify that truncated or misspelled tokens (e.g. SWIGG) do not match in Tier 2."""
    # Substring matching uses the alias as the pattern, so SWIGGY is not in SWIGG
    match = lookup_engine.lookup(raw="SWIGG BLR")
    assert match.merchant == CanonicalMerchant.UNKNOWN
    assert match.category == TransactionCategory.OTHER
    assert match.confidence == 0.0
    assert match.is_resolved is False


# ==============================================================================
# Dual-Signal Interaction Tests (Both Signals Present)
# ==============================================================================


def test_both_signals_agree(lookup_engine: DictionaryLookup) -> None:
    """Verify that agreement between VPA and text boosts confidence to 0.98."""
    match = lookup_engine.lookup(vpa="zomato@paytm", raw="ZOMATO ORDER")
    assert match.merchant == CanonicalMerchant.ZOMATO
    assert match.category == TransactionCategory.DINING
    assert match.matched_via == "both"
    assert match.confidence == 0.98
    assert match.is_aggregator is False


def test_signal_disagreement_vpa_wins(lookup_engine: DictionaryLookup) -> None:
    """Verify that when VPA and raw text disagree, VPA wins with reduced 0.80 confidence."""
    match = lookup_engine.lookup(vpa="swiggy@ybl", raw="ZOMATO")
    assert match.merchant == CanonicalMerchant.SWIGGY
    assert match.category == TransactionCategory.DINING
    assert match.matched_via == "vpa"
    assert match.confidence == 0.80
    assert match.is_aggregator is False


# ==============================================================================
# Aggregator Flagging Tests
# ==============================================================================


def test_aggregator_flag_paytmqr(lookup_engine: DictionaryLookup) -> None:
    """Verify that aggregator QR codes (Paytm QR) are flagged with is_aggregator=True."""
    match = lookup_engine.lookup(vpa="paytmqr123@paytm")
    assert match.merchant == CanonicalMerchant.PAYTM
    assert match.category == TransactionCategory.OTHER
    assert match.is_aggregator is True
    assert match.matched_via == "vpa"
    assert match.confidence == 0.95


def test_aggregator_flag_razorpay(lookup_engine: DictionaryLookup) -> None:
    """Verify Razorpay aggregator detection from raw narration."""
    match = lookup_engine.lookup(raw="RAZORPAY PAYMENT")
    assert match.merchant == CanonicalMerchant.RAZORPAY
    assert match.category == TransactionCategory.OTHER
    assert match.is_aggregator is True
    assert match.matched_via == "alias"


# ==============================================================================
# Fallback and Edge Case Tests
# ==============================================================================


def test_unknown_p2p_vpa(lookup_engine: DictionaryLookup) -> None:
    """Verify that person-to-person (P2P) VPA handles return UNKNOWN."""
    match = lookup_engine.lookup(vpa="rahul@ybl")
    assert match.merchant == CanonicalMerchant.UNKNOWN
    assert match.category == TransactionCategory.OTHER
    assert match.confidence == 0.0
    assert match.matched_via == "none"
    assert match.is_aggregator is False
    assert match.is_resolved is False
    assert match.matched_token is None


def test_empty_inputs_return_unknown(lookup_engine: DictionaryLookup) -> None:
    """Verify that calling lookup with None or empty strings does not raise exceptions."""
    match_none = lookup_engine.lookup()
    assert match_none.merchant == CanonicalMerchant.UNKNOWN
    assert match_none.confidence == 0.0
    assert match_none.matched_via == "none"

    match_empty = lookup_engine.lookup(raw="", vpa="")
    assert match_empty.merchant == CanonicalMerchant.UNKNOWN
    assert match_empty.confidence == 0.0
    assert match_empty.matched_via == "none"


def test_lru_caching(lookup_engine: DictionaryLookup) -> None:
    """Verify that repeated identical lookups hit the internal LRU cache."""
    # First call - cache miss
    _ = lookup_engine.lookup(vpa="uber@okaxis", raw="UBER TRIP")
    info_before = lookup_engine._lookup_cached.cache_info()

    # Second call - cache hit
    _ = lookup_engine.lookup(vpa="uber@okaxis", raw="UBER TRIP")
    info_after = lookup_engine._lookup_cached.cache_info()

    assert info_after.hits == info_before.hits + 1


# ==============================================================================
# Graph Integrity & Validation Tests
# ==============================================================================


def test_duplicate_alias_raises_error() -> None:
    """Verify that injecting a graph with duplicate aliases raises ValueError."""
    conflicting_graph = {
        CanonicalMerchant.SWIGGY: MerchantNode(
            aliases=frozenset({"SWIGGY", "CONFLICT_TOKEN"}),
            vpa_locals=frozenset({"SWIGGY"}),
            category=TransactionCategory.DINING,
        ),
        CanonicalMerchant.ZOMATO: MerchantNode(
            aliases=frozenset({"ZOMATO", "CONFLICT_TOKEN"}),
            vpa_locals=frozenset({"ZOMATO"}),
            category=TransactionCategory.DINING,
        ),
    }

    with pytest.raises(ValueError, match="Duplicate alias 'CONFLICT TOKEN'"):
        DictionaryLookup(graph=conflicting_graph)


def test_duplicate_vpa_local_raises_error() -> None:
    """Verify that injecting a graph with duplicate VPA local-parts raises ValueError."""
    conflicting_graph = {
        CanonicalMerchant.UBER: MerchantNode(
            aliases=frozenset({"UBER"}),
            vpa_locals=frozenset({"COMMONVPA"}),
            category=TransactionCategory.TRANSPORT,
        ),
        CanonicalMerchant.OLA: MerchantNode(
            aliases=frozenset({"OLA"}),
            vpa_locals=frozenset({"COMMONVPA"}),
            category=TransactionCategory.TRANSPORT,
        ),
    }

    with pytest.raises(ValueError, match="Duplicate VPA local 'COMMONVPA'"):
        DictionaryLookup(graph=conflicting_graph)
