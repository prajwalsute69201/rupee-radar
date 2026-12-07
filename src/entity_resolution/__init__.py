"""Entity resolution layer for mapping transaction narrations and VPAs to canonical merchants."""

from __future__ import annotations

from .aliases import AGGREGATOR_MERCHANTS, MERCHANT_ALIASES, CanonicalMerchant
from .matcher import FuzzyMatcher, FuzzyMatchResult
from .resolver import MerchantResolver, ResolutionResult, resolve_merchant

__all__ = [
    "AGGREGATOR_MERCHANTS",
    "MERCHANT_ALIASES",
    "CanonicalMerchant",
    "FuzzyMatchResult",
    "FuzzyMatcher",
    "MerchantResolver",
    "ResolutionResult",
    "resolve_merchant",
]
