"""Fuzzy brand matching layer for personal finance transaction entity resolution.

This module resolves truncated POS descriptors, OCR-garbled merchant names, and
misspelled brand variants (e.g. "SWIGG", "ZOMAT0", "AMZN MKTP US") that cannot
be resolved by the deterministic exact-alias engine (Task 2.4).

Architecture & Design Decisions:
1. RapidFuzz over TheFuzz / difflib:
   - RapidFuzz is written in C++ with SIMD optimizations, thread-safe, and significantly
     faster than Python stdlib `difflib` (which has $O(M \\times N)$ quadratic cost).
   - `thefuzz` (formerly fuzzywuzzy) is merely a thin wrapper around RapidFuzz; using
     RapidFuzz directly eliminates unnecessary dependencies and indirection.
2. WRatio as Default Scorer:
   - `rapidfuzz.fuzz.WRatio` dynamically blends simple ratio, token sort ratio,
     token set ratio, and partial ratio weighted by relative string lengths.
   - This handles reordered words (`AMZN MKTP US` vs `AMZN MKTP`) and partial
     token truncation without fragile heuristic branching.
3. Precomputation & Performance:
   - All alias choices are pre-processed once at `__init__` via `rapidfuzz.utils.default_process`
     (lowercasing and stripping punctuation).
   - In `match()`, `processor=None` is passed to `process.extractOne` to avoid re-normalizing
     the choice list on every transaction row, maximizing statement ingestion throughput.
4. Confidence Mapping (0.6):
   - Fuzzy matches are inherently probabilistic. While exact matches score 1.0, VPA
     matches score 0.9, and token matches score 0.7, fuzzy matches are assigned 0.6
     confidence to indicate that downstream categorization or audit rules should treat
     them with appropriate scrutiny.
5. Aggregator Settlements:
   - Aggregator aliases (e.g. `PAYTMQR`, `RAZORPAY`) resolve to their respective
     `CanonicalMerchant`. This matcher returns the merchant entity; the downstream
     caller/resolver determines `is_aggregator` based on `AGGREGATOR_MERCHANTS`.

Integration Contract with MerchantResolver (Task 2.4):
------------------------------------------------------
In `MerchantResolver.resolve()`, after exact, VPA, and token matching fail:
```python
fuzzy_result = self.fuzzy_matcher.match(normalized_raw, channel=channel)
if fuzzy_result.is_match:
    return ResolutionResult(
        merchant=fuzzy_result.merchant,
        confidence=0.6,
        is_aggregator=fuzzy_result.merchant in AGGREGATOR_MERCHANTS,
        resolved_from="fuzzy",
    )
```
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field
from rapidfuzz import fuzz, process, utils

from src.cleaners.narration_cleaner import PaymentChannel
from src.entity_resolution.aliases import (
    MERCHANT_ALIASES,
    CanonicalMerchant,
)
from src.entity_resolution.resolver import _normalize_merchant_string


class FuzzyMatchResult(BaseModel):
    """Immutable outcome of fuzzy brand matching."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    merchant: CanonicalMerchant = Field(description="Resolved canonical merchant entity")
    score: float = Field(ge=0.0, le=100.0, description="RapidFuzz similarity score (0.0 to 100.0)")
    matched_alias: str | None = Field(
        default=None,
        description="The canonical alias string that produced the match, for auditability",
    )
    resolved_from: str = Field(
        description="Resolution mechanism: 'fuzzy' on match or 'none' if below threshold"
    )

    @property
    def is_match(self) -> bool:
        """Return True if a merchant was successfully matched above threshold."""
        return self.resolved_from == "fuzzy" and self.merchant != CanonicalMerchant.UNKNOWN


class FuzzyMatcher:
    """Thread-safe, precomputed fuzzy string matcher for merchant brand entities."""

    def __init__(
        self,
        aliases: dict[str, CanonicalMerchant] | None = None,
        *,
        threshold: float = 80.0,
        scorer: Callable[..., float] | None = None,
    ) -> None:
        """Initialize the matcher with alias dictionary, score threshold, and scorer.

        Args:
            aliases: Dictionary mapping alias strings to CanonicalMerchant. Defaults
                     to `MERCHANT_ALIASES` from Task 2.4.
            threshold: Minimum RapidFuzz score cutoff (0.0 to 100.0) required to accept
                       a candidate match. Default is 80.0.
            scorer: RapidFuzz string scoring function. Defaults to `fuzz.WRatio`.

        Raises:
            ValueError: If aliases dictionary is empty, if threshold is outside 0-100,
                        or if conflicting duplicate aliases map to different merchants.
        """
        source_aliases = MERCHANT_ALIASES if aliases is None else aliases
        if not source_aliases:
            raise ValueError("FuzzyMatcher requires at least one alias")

        if not (0.0 <= threshold <= 100.0):
            raise ValueError(f"Threshold must be between 0.0 and 100.0, got {threshold}")

        self.threshold: float = threshold
        self.scorer: Callable[..., float] = fuzz.WRatio if scorer is None else scorer

        # Data integrity check: detect duplicate aliases mapping to different merchants
        seen_aliases: dict[str, CanonicalMerchant] = {}
        for raw_alias, merchant in source_aliases.items():
            normalized_key = raw_alias.strip().upper()
            if not normalized_key:
                continue
            if normalized_key in seen_aliases and seen_aliases[normalized_key] != merchant:
                raise ValueError(
                    f"Conflicting duplicate alias '{raw_alias}' maps to multiple merchants: "
                    f"{seen_aliases[normalized_key]} vs {merchant}"
                )
            seen_aliases[normalized_key] = merchant

        # Precompute alias choices once for high-throughput batch extraction
        # Each choice is processed using rapidfuzz.utils.default_process to allow
        # passing processor=None directly into process.extractOne.
        preprocessed_choices: list[str] = []
        original_aliases: list[str] = []
        merchants: list[CanonicalMerchant] = []

        seen_processed: set[str] = set()
        for raw_alias, merchant in source_aliases.items():
            processed = utils.default_process(raw_alias)
            if not processed:
                continue
            # Deduplicate identical preprocessed strings for the same merchant to save comparisons
            if processed in seen_processed:
                continue

            seen_processed.add(processed)
            preprocessed_choices.append(processed)
            original_aliases.append(raw_alias)
            merchants.append(merchant)

        if not preprocessed_choices:
            raise ValueError("FuzzyMatcher requires at least one non-empty alphanumeric alias")

        # Immutable read-only tuples for thread safety
        self._preprocessed_choices: tuple[str, ...] = tuple(preprocessed_choices)
        self._original_aliases: tuple[str, ...] = tuple(original_aliases)
        self._merchants: tuple[CanonicalMerchant, ...] = tuple(merchants)

    def match(
        self,
        raw: str | None,
        *,
        channel: PaymentChannel | None = None,
    ) -> FuzzyMatchResult:
        """Fuzzy match a raw merchant description against canonical merchant aliases.

        Args:
            raw: Raw counterparty, merchant descriptor, or uncleaned narration string.
            channel: Optional PaymentChannel classification from narration cleaner.

        Returns:
            FuzzyMatchResult containing the matched merchant, similarity score,
            matched alias, and resolution status.
        """
        if not raw:
            return FuzzyMatchResult(
                merchant=CanonicalMerchant.UNKNOWN,
                score=0.0,
                matched_alias=None,
                resolved_from="none",
            )

        # Normalize raw string using the canonical Task 2.4 normalizer
        normalized_raw = _normalize_merchant_string(raw, channel=channel)
        if not normalized_raw:
            return FuzzyMatchResult(
                merchant=CanonicalMerchant.UNKNOWN,
                score=0.0,
                matched_alias=None,
                resolved_from="none",
            )

        # Process the query using default_process to match preprocessed choices
        processed_query = utils.default_process(normalized_raw)
        if not processed_query:
            return FuzzyMatchResult(
                merchant=CanonicalMerchant.UNKNOWN,
                score=0.0,
                matched_alias=None,
                resolved_from="none",
            )

        # Execute candidate extraction bypassing per-call choice preprocessing
        match_res = process.extractOne(
            query=processed_query,
            choices=self._preprocessed_choices,
            scorer=self.scorer,
            score_cutoff=self.threshold,
            processor=None,
        )

        if match_res is None:
            return FuzzyMatchResult(
                merchant=CanonicalMerchant.UNKNOWN,
                score=0.0,
                matched_alias=None,
                resolved_from="none",
            )

        _, score, index = match_res
        return FuzzyMatchResult(
            merchant=self._merchants[index],
            score=round(float(score), 2),
            matched_alias=self._original_aliases[index],
            resolved_from="fuzzy",
        )
