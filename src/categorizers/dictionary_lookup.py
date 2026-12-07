"""Tier 2 merchant knowledge graph and dictionary lookup layer.

This module resolves counterparty and merchant identities from UPI Virtual Payment
Address (VPA) handles and bank statement text, maps them to canonical merchant entities,
and assigns canonical expense categories using a curated knowledge graph.

Tiered Categorization Pipeline Contract:
========================================
1. Tier 1 (CategoryRuleEngine): Fast deterministic rules from YAML.
   If Tier 1 confidence is >= 0.8, short-circuit and return Tier 1 result.
2. Tier 2 (DictionaryLookup): Curated relational merchant knowledge graph.
   Invoked when Tier 1 confidence is low (< 0.8) or returns OTHER.
   ```python
   # Tier 1
   result_t1 = rule_engine.categorize(cleaned_description, channel=..., amount=...)
   if result_t1.confidence >= 0.8:
       return result_t1  # high confidence — skip Tier 2

   # Tier 2
   result_t2 = dictionary_lookup.lookup(raw=cleaned_description, vpa=narration.vpa)
   if result_t2.is_resolved and not result_t2.is_aggregator:
       return CategorizationResult(
           category=result_t2.category,
           confidence=result_t2.confidence,
           matched_rule=f"tier2:{result_t2.merchant.value}",
           tier=2,
       )

   # Tier 3 (LLM Fallback): For truly unknown narrations or aggregator QR transactions
   ```
Aggregator Guard:
Tier 2 results with `is_aggregator=True` (e.g., Paytm QR, Razorpay) indicate that the
payment was collected by a third-party aggregator and the ultimate sub-merchant is
masked. These must not short-circuit the pipeline into treating the aggregator as the
spending category; they must be routed to Tier 3 LLM fallback or flagged for manual review.

Key UPI VPA Suffix Facts:
=========================
In the Indian Unified Payments Interface (UPI) ecosystem, the '@suffix' represents the
Payment Service Provider (PSP) or sponsoring banking infrastructure, NOT the payee brand:
- Google Pay: @okaxis, @okhdfcbank, @okicici, @oksbi, @okgoogle
- PhonePe: @ybl (Yes Bank), @ibl (IDFC First), @axl (Axis)
- Paytm: @paytm, @ptyes, @ptaxis, @pthdfc, @ptsbi
- Amazon Pay: @apl
- BHIM: @upi
- Direct Bank VPAs: @hdfcbank, @sbi, @axisbank, @icici, @pnb

Therefore, `swiggy@okaxis` and `swiggy@ybl` both represent Swiggy. The `@suffix` is
stripped and ignored for merchant entity resolution; only the normalized local-part
prefix carries payee identity signals. Bank suffixes (@hdfcbank, @sbi) indicate the
user or merchant's bank account, not a payee identity.
"""

from __future__ import annotations

import functools
import logging
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.categorizers.merchant_graph import MERCHANT_GRAPH, MerchantNode
from src.entity_resolution.aliases import CanonicalMerchant
from src.models.transaction import TransactionCategory

logger = logging.getLogger(__name__)

# Common payment rail noise prefixes in raw statement text
_POS_NOISE_RE: re.Pattern[str] = re.compile(
    r"^(?:(?:POS|UPI|NEFT|RTGS|IMPS|BIL|PUR|DDA|ECOM)[/\s*_-]+"
    r"(?:(?:DEBIT|PURCHASE|CR|DR)[/\s*_-]*)?)+",
    re.IGNORECASE,
)


class MerchantMatch(BaseModel):
    """Immutable outcome of Tier 2 merchant dictionary resolution."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    merchant: CanonicalMerchant = Field(description="Resolved canonical merchant entity")
    category: TransactionCategory = Field(
        description="Canonical transaction category mapped from the merchant"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Resolution confidence score from 0.0 (unresolved) to 1.0 (certain)",
    )
    matched_via: Literal["vpa", "alias", "both", "none"] = Field(
        description="Signal mechanism used for resolution ('vpa', 'alias', 'both', or 'none')"
    )
    is_aggregator: bool = Field(
        description="Flag indicating if counterparty is a payment aggregator/gateway"
    )
    matched_token: str | None = Field(
        default=None,
        description="Specific alias token or VPA local-part prefix that produced the match",
    )

    @property
    def is_resolved(self) -> bool:
        """Return True if merchant was successfully resolved (not UNKNOWN)."""
        return self.merchant != CanonicalMerchant.UNKNOWN


def _normalize(token: str) -> str:
    """Normalize string: uppercase, strip whitespace, keep alphanumeric, space, and @."""
    upper = token.upper().strip()
    cleaned = re.sub(r"[^A-Z0-9\s@]", " ", upper)
    return re.sub(r"\s+", " ", cleaned).strip()


def _normalize_raw(raw: str) -> str:
    """Normalize raw statement text by stripping POS prefixes and cleaning punctuation."""
    cleaned = _POS_NOISE_RE.sub("", raw.strip())
    return _normalize(cleaned)


def _extract_and_normalize_vpa_local(vpa: str) -> str:
    """Extract local part of VPA (before '@') and normalize to alphanumeric characters."""
    local_part = vpa.split("@")[0].strip()
    return re.sub(r"[^A-Z0-9]", "", local_part.upper())


class DictionaryLookup:
    """Tier 2 merchant knowledge graph lookup engine.

    Resolves merchant identities and categories via pre-indexed VPA local-part prefixes
    and text alias tokens with $O(1)$ dictionary lookups and LRU caching.
    """

    def __init__(self, graph: dict[CanonicalMerchant, MerchantNode] | None = None) -> None:
        """Initialize dictionary lookup with a merchant knowledge graph.

        Args:
            graph: Optional custom knowledge graph for testing; defaults to `MERCHANT_GRAPH`.

        Raises:
            ValueError: If an alias or VPA local-part maps to multiple distinct merchants
                        (curation integrity check).
        """
        self._graph = graph if graph is not None else MERCHANT_GRAPH

        self._vpa_index: dict[str, CanonicalMerchant] = {}
        self._alias_index: dict[str, CanonicalMerchant] = {}

        vpa_seen: dict[str, CanonicalMerchant] = {}
        alias_seen: dict[str, CanonicalMerchant] = {}

        # Validate graph integrity and build index mappings
        for merchant, node in self._graph.items():
            for vpa_local in node.vpa_locals:
                norm_vpa = re.sub(r"[^A-Z0-9]", "", vpa_local.upper())
                if not norm_vpa:
                    continue
                if norm_vpa in vpa_seen and vpa_seen[norm_vpa] != merchant:
                    raise ValueError(
                        f"Duplicate VPA local '{norm_vpa}' mapped to multiple merchants: "
                        f"{vpa_seen[norm_vpa]} and {merchant}"
                    )
                vpa_seen[norm_vpa] = merchant
                self._vpa_index[norm_vpa] = merchant

            for alias in node.aliases:
                norm_alias = _normalize(alias)
                if not norm_alias:
                    continue
                if norm_alias in alias_seen and alias_seen[norm_alias] != merchant:
                    raise ValueError(
                        f"Duplicate alias '{norm_alias}' mapped to multiple merchants: "
                        f"{alias_seen[norm_alias]} and {merchant}"
                    )
                alias_seen[norm_alias] = merchant
                self._alias_index[norm_alias] = merchant

        # Sort prefixes and substrings by length descending to ensure most specific match wins
        self._vpa_prefixes: tuple[tuple[str, CanonicalMerchant], ...] = tuple(
            sorted(self._vpa_index.items(), key=lambda x: len(x[0]), reverse=True)
        )
        self._alias_substrings: tuple[tuple[str, CanonicalMerchant], ...] = tuple(
            sorted(self._alias_index.items(), key=lambda x: len(x[0]), reverse=True)
        )

        # Instance-bound LRU cache avoids memory leaks from method-level caching (B019)
        self._lookup_cached = functools.lru_cache(maxsize=2048)(self._resolve_signals)

    def _resolve_signals(
        self,
        normalized_vpa_local: str | None,
        normalized_raw: str | None,
    ) -> tuple[CanonicalMerchant, TransactionCategory, float, str, bool, str | None]:
        """Internal resolution logic operating on normalized strings.

        Returns:
            Tuple of (merchant, category, confidence, matched_via, is_aggregator, matched_token).
        """
        # 1. Resolve via VPA
        vpa_match: tuple[CanonicalMerchant, str] | None = None
        if normalized_vpa_local:
            if normalized_vpa_local in self._vpa_index:
                vpa_match = (self._vpa_index[normalized_vpa_local], normalized_vpa_local)
            else:
                for prefix, merchant in self._vpa_prefixes:
                    if normalized_vpa_local.startswith(prefix):
                        vpa_match = (merchant, prefix)
                        break

        # 2. Resolve via Raw text aliases
        raw_match: tuple[CanonicalMerchant, str, float] | None = None
        if normalized_raw:
            tokens = normalized_raw.split()
            # 2a. Exact token match (confidence 0.85)
            for tok in tokens:
                if tok in self._alias_index:
                    raw_match = (self._alias_index[tok], tok, 0.85)
                    break

            # 2b. Full-alias substring match with word boundaries (confidence 0.70)
            if raw_match is None:
                for alias, merchant in self._alias_substrings:
                    if re.search(rf"\b{re.escape(alias)}\b", normalized_raw):
                        raw_match = (merchant, alias, 0.70)
                        break

        # 3. Combine signals according to tiered arbitration rules
        if vpa_match and raw_match:
            if vpa_match[0] == raw_match[0]:
                # Both signals agree -> boost confidence to 0.98
                merchant = vpa_match[0]
                node = self._graph[merchant]
                return (
                    merchant,
                    node.category,
                    0.98,
                    "both",
                    node.is_aggregator,
                    vpa_match[1],
                )
            else:
                # Disagreement: VPA wins as the more reliable structured handle; confidence 0.80
                logger.info(
                    "Signal disagreement: VPA resolved to '%s' while raw text resolved to '%s'. VPA selected.",
                    vpa_match[0],
                    raw_match[0],
                )
                merchant = vpa_match[0]
                node = self._graph[merchant]
                return (
                    merchant,
                    node.category,
                    0.80,
                    "vpa",
                    node.is_aggregator,
                    vpa_match[1],
                )

        if vpa_match:
            merchant = vpa_match[0]
            node = self._graph[merchant]
            return (
                merchant,
                node.category,
                0.95,
                "vpa",
                node.is_aggregator,
                vpa_match[1],
            )

        if raw_match:
            merchant = raw_match[0]
            node = self._graph[merchant]
            return (
                merchant,
                node.category,
                raw_match[2],
                "alias",
                node.is_aggregator,
                raw_match[1],
            )

        # Unresolved
        return (
            CanonicalMerchant.UNKNOWN,
            TransactionCategory.OTHER,
            0.0,
            "none",
            False,
            None,
        )

    def lookup(self, *, raw: str | None = None, vpa: str | None = None) -> MerchantMatch:
        """Resolve merchant entity and canonical category from text and UPI VPA signals.

        Args:
            raw: Raw statement narration or cleaned description text.
            vpa: UPI Virtual Payment Address (e.g. `swiggy@okaxis`, `merchant@ybl`).

        Returns:
            MerchantMatch containing resolved merchant, category, confidence, and mechanism.
        """
        norm_vpa_local: str | None = None
        if vpa is not None:
            vpa_extracted = _extract_and_normalize_vpa_local(vpa)
            if vpa_extracted:
                norm_vpa_local = vpa_extracted

        norm_raw: str | None = None
        if raw is not None:
            raw_cleaned = _normalize_raw(raw)
            if raw_cleaned:
                norm_raw = raw_cleaned

        merchant, category, confidence, matched_via, is_aggregator, matched_token = (
            self._lookup_cached(norm_vpa_local, norm_raw)
        )

        return MerchantMatch(
            merchant=merchant,
            category=category,
            confidence=confidence,
            matched_via=matched_via,  # type: ignore[arg-type]
            is_aggregator=is_aggregator,
            matched_token=matched_token,
        )
