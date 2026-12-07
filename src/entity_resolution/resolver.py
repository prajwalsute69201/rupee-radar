"""UPI and POS entity resolution layer for personal finance transaction processing.

This module resolves raw narration strings, counterparty names, and UPI VPA handles
into canonical merchant entities (e.g. Swiggy, Uber, Amazon, Zomato).

Design Principles:
1. Deterministic Multi-Tier Resolution:
   - Tier 1: Exact match against curated merchant alias taxonomy (confidence=1.0).
   - Tier 2: UPI VPA handle fallback matching (confidence=0.9).
   - Tier 3: Token and n-gram keyword matching (confidence=0.7).
   - Fallback: Unknown/unresolved entity (confidence=0.0).
2. Rail-Specific Normalization:
   Cleans channel prefixes (POS, UPI, P2M), card network brands (VISA, MASTERCARD),
   card number masks (XXXXXXXX1234), trailing order markers, and city suffixes.
3. Payment Aggregator Detection:
   Identifies settlement aggregators (Paytm QR, Razorpay, BillDesk, Cashfree, Instamojo)
   where the underlying merchant may be masked.
4. Performance & Immutability:
   Normalized entity lookups are cached via `functools.lru_cache` for high throughput
   across large statement batches. Results are returned as frozen Pydantic models.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.cleaners.narration_cleaner import PaymentChannel
from src.entity_resolution.aliases import (
    AGGREGATOR_MERCHANTS,
    MERCHANT_ALIASES,
    CanonicalMerchant,
)


class ResolutionResult(BaseModel):
    """Immutable outcome of merchant entity resolution."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    merchant: CanonicalMerchant = Field(description="Resolved canonical merchant entity")
    confidence: float = Field(
        ge=0.0, le=1.0, description="Confidence score of resolution (0.0 to 1.0)"
    )
    is_aggregator: bool = Field(
        default=False, description="Flag indicating if counterparty is a payment aggregator/gateway"
    )
    resolved_from: str = Field(
        description="Resolution mechanism: 'exact', 'vpa', 'token', or 'none'"
    )

    @property
    def is_resolved(self) -> bool:
        """Return True if merchant was successfully resolved (not UNKNOWN)."""
        return self.merchant != CanonicalMerchant.UNKNOWN


# --- Regular Expressions for Normalization ---

_PREFIX_RE: re.Pattern[str] = re.compile(
    r"^(?:(?:UPI|POS|P2M|P2A|P2P|BIL|VPS|INF|PUR|E-?COM)[/\s*_-]+"
    r"(?:(?:DEBIT|PURCHASE|CR|DR)[/\s*_-]*)?"
    r"(?:\d+[/\s*_-]+)?)+",
    re.IGNORECASE,
)

_CARD_NETWORKS_RE: re.Pattern[str] = re.compile(
    r"\b(VISA|MASTERCARD|MASTER|RUPAY|DDA|MAESTRO|AMEX|CIRRUS|DINERS|DISCOVER)\b",
    re.IGNORECASE,
)

_CARD_MASK_RE: re.Pattern[str] = re.compile(
    r"\b(?:\d{4}[X*]{4,}\d{4}|[X*]{4,}\d{4}|\d{4}[X*]{4,}|\d{12,19})\b",
    re.IGNORECASE,
)

_POS_TERMINAL_OR_DIGITS_RE: re.Pattern[str] = re.compile(
    r"\b\d{4}\b",
    re.IGNORECASE,
)

_TRAILING_NOISE_RE: re.Pattern[str] = re.compile(
    r"(?:\*ORDER\w*|\*[A-Z0-9]{4,}|@[A-Z0-9.-]+|\s+\d{4,})+$",
    re.IGNORECASE,
)

_CITY_RE: re.Pattern[str] = re.compile(
    r"\b(MUMBAI|BANGALORE|BENGALURU|DELHI|NEW DELHI|HYDERABAD|CHENNAI|PUNE|"
    r"KOLKATA|GURGAON|GURUGRAM|NOIDA|AHMEDABAD|JAIPUR|CHANDIGARH)\b",
    re.IGNORECASE,
)

_AGGREGATOR_PREFIXES: tuple[tuple[str, CanonicalMerchant], ...] = (
    ("PAYTMQR", CanonicalMerchant.PAYTM),
    ("PAYTM-QR", CanonicalMerchant.PAYTM),
    ("RAZORPAY", CanonicalMerchant.RAZORPAY),
    ("RZP", CanonicalMerchant.RAZORPAY),
    ("BILLDESK", CanonicalMerchant.BILLDESK),
    ("CASHFREE", CanonicalMerchant.CASHFREE),
    ("INSTAMOJO", CanonicalMerchant.INSTAMOJO),
)


def _normalize_merchant_string(raw: str | None, channel: PaymentChannel | None = None) -> str:
    """Normalize raw narration or counterparty string for entity resolution.

    Applies rail-specific cleaning: removes payment rail prefixes, card networks,
    masked card numbers, trailing order references, and city markers.
    """
    if not raw:
        return ""

    # Normalize unicode representations and convert to uppercase
    text = unicodedata.normalize("NFKC", raw).upper()
    # Replace non-breaking spaces and zero-width spaces with regular spaces
    text = text.replace("\u00a0", " ").replace("\u200b", "")

    # Strip payment rail prefixes
    text = _PREFIX_RE.sub(" ", text)

    # Strip card networks and card number masks
    text = _CARD_NETWORKS_RE.sub(" ", text)
    text = _CARD_MASK_RE.sub(" ", text)

    # POS-specific cleaning: strip isolated 4-digit card fragments or terminal numbers
    if channel == PaymentChannel.POS:
        text = _POS_TERMINAL_OR_DIGITS_RE.sub(" ", text)

    # Strip trailing noise (order codes, terminal IDs, VPA domain suffixes)
    text = _TRAILING_NOISE_RE.sub(" ", text)

    # Strip city markers
    text = _CITY_RE.sub(" ", text)

    # Replace noise punctuation with spaces
    text = re.sub(r"[*\/_#;:]", " ", text)

    # Collapse whitespace and trim
    return re.sub(r"\s+", " ", text).strip()


@functools.lru_cache(maxsize=1024)
def _resolve_cached(
    normalized_raw: str,
    vpa_local: str | None,
) -> tuple[CanonicalMerchant, float, bool, str]:
    """Pure cached resolution implementation for normalized inputs.

    Returns:
        tuple[CanonicalMerchant, confidence, is_aggregator, resolved_from]
    """
    # --- Tier 1: Raw String Exact & Aggregator Prefix Match ---
    if normalized_raw:
        if normalized_raw in MERCHANT_ALIASES:
            merchant = MERCHANT_ALIASES[normalized_raw]
            is_agg = merchant in AGGREGATOR_MERCHANTS
            return (merchant, 1.0, is_agg, "exact")

        for prefix, agg_merchant in _AGGREGATOR_PREFIXES:
            if normalized_raw.startswith(prefix):
                return (agg_merchant, 1.0, True, "exact")

        # --- Tier 3: Token & N-Gram Matching on Raw String ---
        tokens = normalized_raw.split()
        if len(tokens) > 1:
            # Check 2-token n-grams first to prioritize compound merchants (e.g. "AMAZON PRIME")
            for i in range(len(tokens) - 1):
                bigram = f"{tokens[i]} {tokens[i + 1]}"
                if bigram in MERCHANT_ALIASES:
                    merchant = MERCHANT_ALIASES[bigram]
                    is_agg = merchant in AGGREGATOR_MERCHANTS
                    return (merchant, 0.7, is_agg, "token")

        # Check individual tokens
        for token in tokens:
            if token in MERCHANT_ALIASES:
                merchant = MERCHANT_ALIASES[token]
                is_agg = merchant in AGGREGATOR_MERCHANTS
                return (merchant, 0.7, is_agg, "token")

            for prefix, agg_merchant in _AGGREGATOR_PREFIXES:
                if token.startswith(prefix):
                    return (agg_merchant, 0.7, True, "token")

    # --- Tier 2: VPA Local-Part Fallback Matching ---
    if vpa_local:
        if vpa_local in MERCHANT_ALIASES:
            merchant = MERCHANT_ALIASES[vpa_local]
            is_agg = merchant in AGGREGATOR_MERCHANTS
            return (merchant, 0.9, is_agg, "vpa")

        for prefix, agg_merchant in _AGGREGATOR_PREFIXES:
            if vpa_local.startswith(prefix):
                return (agg_merchant, 0.9, True, "vpa")

        # Split VPA local part by delimiters (e.g. swiggy.food, uber-india)
        vpa_subtokens = [t for t in re.split(r"[._-]+", vpa_local) if t]
        for subtoken in vpa_subtokens:
            if subtoken in MERCHANT_ALIASES:
                merchant = MERCHANT_ALIASES[subtoken]
                is_agg = merchant in AGGREGATOR_MERCHANTS
                return (merchant, 0.9, is_agg, "vpa")

            for prefix, agg_merchant in _AGGREGATOR_PREFIXES:
                if subtoken.startswith(prefix):
                    return (agg_merchant, 0.9, True, "vpa")

    # --- Fallback: Unresolved ---
    return (CanonicalMerchant.UNKNOWN, 0.0, False, "none")


class MerchantResolver:
    """Configurable resolver mapping bank transaction descriptors to canonical merchants."""

    def __init__(self, aliases: dict[str, CanonicalMerchant] | None = None) -> None:
        """Initialize the resolver with optional custom alias overrides."""
        self._custom_aliases: dict[str, CanonicalMerchant] | None = aliases

    def resolve(
        self,
        raw: str | None,
        *,
        vpa: str | None = None,
        channel: PaymentChannel | None = None,
    ) -> ResolutionResult:
        """Resolve a raw merchant description, UPI VPA, and payment channel into a canonical merchant.

        Args:
            raw: Raw counterparty, merchant descriptor, or uncleaned narration.
            vpa: Optional Virtual Payment Address (e.g. swiggy@okaxis).
            channel: Optional PaymentChannel classification from narration cleaner.

        Returns:
            Immutable ResolutionResult containing canonical merchant, confidence, and audit trail.
        """
        normalized_raw = _normalize_merchant_string(raw, channel)

        # Extract local part of VPA if provided
        vpa_local: str | None = None
        if vpa:
            vpa_clean = vpa.strip()
            if "@" in vpa_clean:
                vpa_local = vpa_clean.split("@", 1)[0].upper()
            elif vpa_clean:
                vpa_local = vpa_clean.upper()

        if self._custom_aliases is None:
            # Use cached default resolution
            merchant, confidence, is_aggregator, resolved_from = _resolve_cached(
                normalized_raw, vpa_local
            )
        else:
            # Custom alias dictionary provided; bypass global cache
            merchant, confidence, is_aggregator, resolved_from = self._resolve_uncached(
                normalized_raw, vpa_local, self._custom_aliases
            )

        return ResolutionResult(
            merchant=merchant,
            confidence=confidence,
            is_aggregator=is_aggregator,
            resolved_from=resolved_from,
        )

    @staticmethod
    def _resolve_uncached(
        normalized_raw: str,
        vpa_local: str | None,
        aliases: dict[str, CanonicalMerchant],
    ) -> tuple[CanonicalMerchant, float, bool, str]:
        """Resolve against a custom alias dictionary."""
        if normalized_raw:
            if normalized_raw in aliases:
                m = aliases[normalized_raw]
                return (m, 1.0, m in AGGREGATOR_MERCHANTS, "exact")

            for prefix, agg_m in _AGGREGATOR_PREFIXES:
                if normalized_raw.startswith(prefix):
                    return (agg_m, 1.0, True, "exact")

            tokens = normalized_raw.split()
            for token in tokens:
                if token in aliases:
                    m = aliases[token]
                    return (m, 0.7, m in AGGREGATOR_MERCHANTS, "token")

        if vpa_local:
            if vpa_local in aliases:
                m = aliases[vpa_local]
                return (m, 0.9, m in AGGREGATOR_MERCHANTS, "vpa")

            vpa_subtokens = [t for t in re.split(r"[._-]+", vpa_local) if t]
            for subtoken in vpa_subtokens:
                if subtoken in aliases:
                    m = aliases[subtoken]
                    return (m, 0.9, m in AGGREGATOR_MERCHANTS, "vpa")

        return (CanonicalMerchant.UNKNOWN, 0.0, False, "none")

    def cache_info(self) -> Any:
        """Return cache statistics for the resolver lookup cache."""
        return _resolve_cached.cache_info()

    def cache_clear(self) -> None:
        """Clear the internal resolution cache."""
        _resolve_cached.cache_clear()


_DEFAULT_RESOLVER = MerchantResolver()


def resolve_merchant(
    raw: str | None,
    *,
    vpa: str | None = None,
    channel: PaymentChannel | None = None,
) -> ResolutionResult:
    """Convenience function resolving raw merchant descriptors, VPAs, and channels."""
    return _DEFAULT_RESOLVER.resolve(raw, vpa=vpa, channel=channel)
