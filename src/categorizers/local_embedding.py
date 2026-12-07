"""Tier 3 local semantic classifier using local sentence embeddings.

This module provides offline, zero-cloud semantic classification using a lightweight
local sentence-embedding model (sentence-transformers/all-MiniLM-L6-v2). It classifies
ambiguous narrations that could not be confidently categorized by Tier 1 (rules engine)
or Tier 2 (merchant knowledge graph), but carry strong semantic similarity to canonical
category anchor descriptions.

Architecture Principles (Tier 3):
=================================
1. Local & Private:
   Runs entirely on local CPU with zero network API calls and zero data leakage.
2. Lightweight CPU Inference:
   `all-MiniLM-L6-v2` produces 384-dimensional dense vectors, requires only ~22MB of
   RAM/disk storage, and encodes in ~5-15ms per transaction on commodity CPUs.
3. Brute-Force Dot-Product Search:
   Given a small anchor pool (~10 categories x 3-5 phrases = ~35-50 vectors), normalized
   vector dot product with NumPy is faster, simpler, and less error-prone than maintaining
   a heavyweight vector index (e.g. FAISS, ChromaDB).
4. Intent over Identity:
   Anchor texts model category *intent* ("electricity bill payment", "mobile phone recharge")
   rather than specific brand names (which belong to Tier 2's merchant dictionary).

Tiered Categorization Pipeline Contract:
========================================
```python
# Tier 1: Fast deterministic rules
result_t1 = rule_engine.categorize(cleaned_description, channel=..., amount=...)
if result_t1.confidence >= 0.8:
    return result_t1

# Tier 2: Relational merchant knowledge graph
result_t2 = dictionary_lookup.lookup(raw=cleaned_description, vpa=narration.vpa)
if result_t2.is_resolved and not result_t2.is_aggregator and result_t2.confidence >= 0.85:
    return CategorizationResult(
        category=result_t2.category,
        confidence=result_t2.confidence,
        matched_rule=f"tier2:{result_t2.merchant.value}",
        tier=2,
    )

# Tier 3 (this module): Local semantic embeddings
result_t3 = semantic_classifier.classify(cleaned_description)
if result_t3.is_confident:
    return CategorizationResult(
        category=result_t3.category,
        confidence=result_t3.confidence,
        matched_rule=f"tier3:{result_t3.matched_anchor}",
        tier=3,
    )

# Tier 4: LLM fallback (Gemini API) for novel, multi-intent, or non-English narrations
return llm_fallback.categorize(cleaned_description)
```

Aggregator Guard:
Tier 3 must never override Tier 2's `is_aggregator=True` flag. Aggregator collections
(e.g., Paytm QR, Razorpay) mask the underlying merchant; guessing a spending category
from generic aggregator descriptors corrupts budget analytics and must be routed to
Tier 4 LLM fallback or user inspection.
"""

from __future__ import annotations

import functools
import logging
import re
from typing import TYPE_CHECKING

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

try:
    from sentence_transformers import SentenceTransformer
except ImportError:  # pragma: no cover - optional heavy Tier 3 dependency
    SentenceTransformer = None

from src.models.transaction import TransactionCategory

if TYPE_CHECKING:
    import numpy.typing as npt

logger = logging.getLogger(__name__)


class SemanticMatchResult(BaseModel):
    """Immutable outcome of Tier 3 local semantic embedding classification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(
        description="Assigned canonical transaction expense or income category"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Calibrated classification confidence score in [0.0, 1.0]",
    )
    matched_anchor: str | None = Field(
        default=None,
        description="The representative category anchor phrase with the highest similarity",
    )
    similarity: float = Field(
        ge=-1.0,
        le=1.0,
        description="Raw cosine similarity score in [-1.0, 1.0] between query and anchor",
    )
    tier: int = Field(
        default=3,
        description="Categorization tier (1=Rules, 2=Knowledge Graph, 3=Local Semantic, 4=LLM)",
    )

    @property
    def is_confident(self) -> bool:
        """Return True if confidence meets or exceeds Tier 3 standard threshold (0.6)."""
        return self.confidence >= 0.6


# ==============================================================================
# Category Semantic Anchor Descriptions
# Short, natural descriptions of transaction intent (excluding OTHER and TRANSFER)
# ==============================================================================

CATEGORY_ANCHORS: dict[TransactionCategory, list[str]] = {
    TransactionCategory.DINING: [
        "restaurant meal payment",
        "food delivery order",
        "cafe coffee purchase",
        "dining out expense",
    ],
    TransactionCategory.GROCERIES: [
        "supermarket grocery purchase",
        "vegetable and fruit shopping",
        "daily needs store payment",
        "kirana store bill",
    ],
    TransactionCategory.TRANSPORT: [
        "cab ride payment",
        "fuel petrol diesel purchase",
        "train ticket booking",
        "auto rickshaw fare",
    ],
    TransactionCategory.UTILITIES: [
        "electricity bill payment",
        "mobile phone recharge",
        "broadband internet bill",
        "water gas utility payment",
    ],
    TransactionCategory.SHOPPING: [
        "online shopping purchase",
        "clothing apparel store",
        "electronics gadget purchase",
        "department store bill",
    ],
    TransactionCategory.ENTERTAINMENT: [
        "movie ticket booking",
        "streaming subscription payment",
        "concert event ticket",
        "gaming purchase",
    ],
    TransactionCategory.HEALTHCARE: [
        "pharmacy medicine purchase",
        "hospital clinic bill",
        "doctor consultation fee",
        "diagnostic lab test",
    ],
    TransactionCategory.INCOME: [
        "salary credit",
        "interest income credit",
        "refund received",
        "freelance payment received",
    ],
    TransactionCategory.RENT: [
        "monthly house rent payment",
        "apartment rent transfer",
    ],
    TransactionCategory.SAVINGS: [
        "mutual fund investment",
        "fixed deposit transfer",
        "savings account deposit",
    ],
}


class LocalSemanticClassifier:
    """Local sentence-embedding classifier for transaction narrations.

    Pre-encodes category anchor vectors once at initialization and classifies query
    narrations via normalized cosine similarity and calibrated confidence scaling.
    """

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        *,
        similarity_threshold: float = 0.45,
        anchors: dict[TransactionCategory, list[str]] | None = None,
    ) -> None:
        """Initialize the local semantic classifier.

        Args:
            model_name: HuggingFace sentence-transformers model identifier or local path.
            similarity_threshold: Minimum cosine similarity required to accept an anchor match.
            anchors: Optional custom category anchor dictionary for testing; defaults
                     to `CATEGORY_ANCHORS`.
        """
        if SentenceTransformer is None:
            raise ImportError(
                "sentence-transformers is required to instantiate LocalSemanticClassifier."
            )
        self._model_name = model_name
        self._similarity_threshold = similarity_threshold
        self._model = SentenceTransformer(model_name)

        anchor_dict = anchors if anchors is not None else CATEGORY_ANCHORS

        # Flatten anchors into aligned parallel lists
        self._anchor_texts: list[str] = []
        self._anchor_categories: list[TransactionCategory] = []
        for cat, phrases in anchor_dict.items():
            for phrase in phrases:
                self._anchor_texts.append(phrase)
                self._anchor_categories.append(cat)

        # Pre-encode all category anchors once at initialization
        if self._anchor_texts:
            encoded = self._model.encode(
                self._anchor_texts,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            self._anchor_embeddings: npt.NDArray[np.float32] = np.asarray(encoded, dtype=np.float32)
        else:
            self._anchor_embeddings = np.empty((0, 384), dtype=np.float32)

        # Instance-level LRU cache avoids memory leaks on discarded instances (flake8-bugbear B019)
        self._classify_cached = functools.lru_cache(maxsize=1024)(self._compute_similarity)

    @property
    def anchor_count(self) -> int:
        """Return total count of pre-encoded semantic anchor phrases."""
        return len(self._anchor_texts)

    @property
    def similarity_threshold(self) -> float:
        """Return the minimum cosine similarity threshold."""
        return self._similarity_threshold

    def _compute_similarity(
        self,
        normalized_desc: str,
    ) -> tuple[TransactionCategory, float, str | None, float]:
        """Compute cosine similarity against anchor embeddings with calibrated confidence.

        Returns:
            Tuple of (category, confidence, matched_anchor, raw_similarity).
        """
        if self.anchor_count == 0:
            return (TransactionCategory.OTHER, 0.0, None, 0.0)

        # Encode query description with unit normalization
        query_emb: npt.NDArray[np.float32] = np.asarray(
            self._model.encode(
                [normalized_desc],
                normalize_embeddings=True,
                show_progress_bar=False,
            ),
            dtype=np.float32,
        )

        # Dot product of unit-normalized vectors equals cosine similarity
        sims: npt.NDArray[np.float32] = (self._anchor_embeddings @ query_emb.T).flatten()
        best_idx = int(np.argmax(sims))
        best_sim = float(sims[best_idx])

        # If highest similarity falls below threshold, reject classification
        if best_sim < self._similarity_threshold:
            return (TransactionCategory.OTHER, 0.0, None, 0.0)

        # Calibrated confidence mapping:
        # Cosine similarity typically ranges from 0.2 to 0.8 on real narrations.
        # Maps [0.3, 1.0] linearly to [0.0, 1.0], bounded at [0.0, 0.95].
        confidence = min(0.95, max(0.0, (best_sim - 0.3) / 0.7))

        return (
            self._anchor_categories[best_idx],
            confidence,
            self._anchor_texts[best_idx],
            best_sim,
        )

    def classify(self, description: str) -> SemanticMatchResult:
        """Classify a transaction description by semantic similarity to category anchors.

        Args:
            description: Cleaned narration or counterparty text.

        Returns:
            SemanticMatchResult with assigned category, calibrated confidence, and similarity.
        """
        if not description or not description.strip():
            return SemanticMatchResult(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                matched_anchor=None,
                similarity=0.0,
                tier=3,
            )

        normalized_desc = re.sub(r"\s+", " ", description.strip()).lower()
        category, confidence, matched_anchor, similarity = self._classify_cached(normalized_desc)

        return SemanticMatchResult(
            category=category,
            confidence=confidence,
            matched_anchor=matched_anchor,
            similarity=similarity,
            tier=3,
        )
