"""Cascading multi-tier router for financial transaction categorization.

This module orchestrates Tiers 1-4 in cost-ascending order, short-circuiting on
confident classifications to ensure that expensive or high-latency tiers (especially
Tier 4 LLM fallback) are only invoked when cheaper tiers cannot resolve a transaction.

Cascading Architecture Overview:
--------------------------------
Tier 1: CategoryRuleEngine (~0 cost, <1ms)
    Deterministic regex and keyword rules loaded from YAML configuration.
    High confidence (>= 0.8) short-circuits the pipeline immediately.
    Rules with low confidence (e.g. catch-all OTHER at 0.1) fall through.

Tier 2: DictionaryLookup (~0 cost, <1ms)
    Relational merchant knowledge graph resolving counterparty identities from UPI
    VPAs and statement text tokens. Direct VPA matches (0.95) short-circuit;
    weak alias substring matches (0.70) fall through to Tier 3.
    Aggregator Guard: If marked as an aggregator (e.g. Paytm QR, Razorpay),
    escalation to Tiers 3/4 is halted and routed to manual review.

Tier 3: LocalSemanticClassifier (~0 cost, ~5-15ms CPU)
    Offline sentence-embedding similarity against canonical category anchor intent
    descriptions using sentence-transformers/all-MiniLM-L6-v2. Evaluated when
    Tiers 1 & 2 fail. Confident matches (>= 0.6) short-circuit Tier 4.

Tier 4: LLMFallbackCategorizer (API cost + ~1-3s latency)
    Zero-PII structured LLM fallback using Google Gemini 2.5 Flash with mandatory
    local PII redaction and store=False. Invoked as a strict last resort only
    when GEMINI_API_KEY is configured and all local tiers fail.

Privacy & Regulatory Compliance (DPDP Act 2023 & RBI Localisation):
--------------------------------------------------------------------
- Zero PII leaves the local machine. All sensitive tokens (accounts, card PANs,
  VPAs, phone numbers, UTRs) are redacted locally before any Tier 4 API call.
- Tier 4 calls explicitly specify store=False to prevent prompt retention.
- No PII is logged at any debug or error level. Only tier IDs and scores are logged.

Transaction Model Contract Integration:
---------------------------------------
```python
outcome = router.categorize(
    cleaned_description,
    channel=narration.channel,
    amount=transaction.amount,
    vpa=narration.vpa,
)
transaction.category = outcome.category
if outcome.needs_manual_review:
    transaction.notes = f"[MANUAL_REVIEW: tier={outcome.tier}]"
```
"""

from __future__ import annotations

import logging
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.categorizers.dictionary_lookup import DictionaryLookup
from src.categorizers.llm_fallback import LLMFallbackCategorizer
from src.categorizers.local_embedding import LocalSemanticClassifier
from src.categorizers.rules_engine import CategoryRuleEngine
from src.cleaners.narration_cleaner import PaymentChannel
from src.models.transaction import TransactionCategory

logger = logging.getLogger(__name__)


class RouterConfig(BaseModel):
    """Configurable routing policies and confidence thresholds for the hybrid cascade.

    Threshold Rationale:
    --------------------
    - tier1_min_confidence (0.8):
        Deterministic regex/literal rules. Rules with lower confidence (such as the catch-all
        OTHER rule at 0.1) should not short-circuit; Tier 2/3 can provide higher fidelity.
    - tier2_min_confidence (0.85):
        Knowledge graph lookup. Substring alias matches (0.70) are too ambiguous to skip
        Tier 3 semantic search, whereas direct VPA matches (0.95) safely short-circuit.
    - tier3_min_confidence (0.6):
        Local sentence-embedding classifier. Probabilistic cosine similarity calibrated
        against category anchor pools; 0.6 is the validated threshold for intent matching.
    - tier4_enabled (True):
        Flag to enable/disable external Gemini API calls. If False, unresolved transactions
        fall back to manual review with zero external network overhead.
    - tier4_min_confidence (0.7):
        LLM outputs are accepted only when reasonably confident; lower confidence indicates
        ambiguity and avoids wasting cloud inference credits on noisy transactions.
    - aggregator_requires_manual_review (True):
        When Tier 2 resolves an aggregator/payment gateway (e.g., Paytm QR, Razorpay),
        the true underlying merchant is masked. Tier 3/4 guessing would produce false
        positives; flagging for manual review ensures accounting accuracy.
    - min_description_length_for_llm (10):
        Short descriptors (e.g. "TXN", "PAID", "ATM") lack semantic signal for an LLM
        to categorize reliably; skipping Tier 4 saves API latency and cost.
    """

    model_config = ConfigDict(frozen=True)

    tier1_min_confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    tier2_min_confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    tier3_min_confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    tier4_enabled: bool = True
    tier4_min_confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    aggregator_requires_manual_review: bool = True
    min_description_length_for_llm: int = 10


class CategorizationOutcome(BaseModel):
    """Unified classification outcome returned by the HybridRouter across all tiers."""

    model_config = ConfigDict(frozen=True)

    category: TransactionCategory
    confidence: float = Field(ge=0.0, le=1.0)
    tier: int  # 1, 2, 3, 4, or 0 (unresolved)
    matched_rule: str | None = Field(
        default=None,
        description="Matched rule name, merchant identifier, anchor text, or 'tier4:llm'",
    )
    needs_manual_review: bool = False
    reasoning: str | None = Field(
        default=None,
        description="Reasoning string populated exclusively for Tier 4 LLM classifications",
    )

    @property
    def is_resolved(self) -> bool:
        """Return True if transaction was categorized at tier > 0 with confidence >= 0.5."""
        return self.tier > 0 and self.confidence >= 0.5


class HybridRouter:
    """Cascading multi-tier router for financial transaction categorization.

    Chains Tiers 1-4 in cost-ascending order, short-circuiting as soon as a tier
    yields a sufficiently confident categorization result:
      - Tier 1: Fast deterministic rules and regex (CategoryRuleEngine)
      - Tier 2: Relational merchant knowledge graph & VPA lookup (DictionaryLookup)
      - Tier 3: Local semantic sentence-embeddings (LocalSemanticClassifier)
      - Tier 4: Zero-PII structured LLM fallback (LLMFallbackCategorizer)

    Privacy & Operational Guarantees:
    ---------------------------------
    1. Zero PII Leakage:
       The router never transmits raw descriptions or personal identifiers directly.
       Tier 4 pre-redacts all sensitive financial tokens prior to API invocation.
    2. Aggregator Isolation:
       Payment aggregators (e.g. Paytm QR, Razorpay) mask the end merchant. The router
       halts progression to Tiers 3/4 and routes directly to manual review.
    3. Thread Safety:
       Stateless after construction; all tier instances and configurations are frozen
       and safe for concurrent read operations across worker threads.
    """

    def __init__(
        self,
        rule_engine: CategoryRuleEngine,
        dictionary_lookup: DictionaryLookup,
        semantic_classifier: LocalSemanticClassifier | None = None,
        llm_fallback: LLMFallbackCategorizer | None = None,
        config: RouterConfig | None = None,
    ) -> None:
        """Initialize the cascading hybrid router.

        Args:
            rule_engine: Tier 1 deterministic rules engine (required).
            dictionary_lookup: Tier 2 merchant knowledge graph (required).
            semantic_classifier: Tier 3 local sentence embedding model (optional).
            llm_fallback: Tier 4 zero-PII Gemini fallback engine (optional).
            config: RouterConfig thresholds and policies (defaults to standard config).
        """
        self.rule_engine = rule_engine
        self.dictionary_lookup = dictionary_lookup
        self.semantic_classifier = semantic_classifier
        self.llm_fallback = llm_fallback
        self.config = config or RouterConfig()

    def categorize(
        self,
        description: str,
        *,
        channel: PaymentChannel | None = None,
        amount: Decimal | None = None,
        vpa: str | None = None,
    ) -> CategorizationOutcome:
        """Categorize a transaction narration through the multi-tier cascade.

        Args:
            description: Cleaned narration or counterparty text.
            channel: Payment rail channel if identified, or None.
            amount: Transaction absolute amount if available, or None.
            vpa: Virtual Payment Address handle if extracted from UPI, or None.

        Returns:
            CategorizationOutcome with resolved category, confidence, tier, and review flag.
        """
        desc_clean = description.strip() if description else ""
        vpa_clean = vpa.strip() if vpa else ""

        # Step 0: Pre-flight checks
        # If both description and VPA are empty, reject immediately without touching tiers.
        if not desc_clean and not vpa_clean:
            logger.debug("Pre-flight check: both description and VPA are empty (tier=0)")
            return CategorizationOutcome(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                tier=0,
                matched_rule=None,
                needs_manual_review=True,
            )

        # Step 1: Tier 1 (Rules Engine) - only evaluated if description is non-empty
        if desc_clean:
            t1 = self.rule_engine.categorize(description, channel=channel, amount=amount)
            logger.debug(
                "Tier 1 evaluation complete: category=%s, confidence=%.2f",
                t1.category.value,
                t1.confidence,
            )
            if t1.confidence >= self.config.tier1_min_confidence:
                return CategorizationOutcome(
                    category=t1.category,
                    confidence=t1.confidence,
                    tier=1,
                    matched_rule=t1.matched_rule,
                    needs_manual_review=False,
                )

        # Step 2: Tier 2 (Merchant Graph / Dictionary Lookup)
        t2 = self.dictionary_lookup.lookup(
            raw=description if desc_clean else None,
            vpa=vpa if vpa_clean else None,
        )
        logger.debug(
            "Tier 2 evaluation complete: is_resolved=%s, is_aggregator=%s, confidence=%.2f",
            t2.is_resolved,
            t2.is_aggregator,
            t2.confidence,
        )

        if t2.is_resolved and not t2.is_aggregator:
            if t2.confidence >= self.config.tier2_min_confidence:
                return CategorizationOutcome(
                    category=t2.category,
                    confidence=t2.confidence,
                    tier=2,
                    matched_rule=f"tier2:{t2.merchant.value}",
                    needs_manual_review=False,
                )

        # Aggregator guard: if T2 flagged aggregator, do NOT proceed to T3/T4
        if t2.is_resolved and t2.is_aggregator and self.config.aggregator_requires_manual_review:
            logger.debug("Tier 2 aggregator guard triggered for merchant: %s", t2.merchant.value)
            return CategorizationOutcome(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                tier=2,
                matched_rule=f"aggregator:{t2.merchant.value}",
                needs_manual_review=True,
            )

        # Step 3: Tier 3 (Semantic Classifier) - only if self.semantic_classifier is present
        if self.semantic_classifier is not None and desc_clean:
            t3 = self.semantic_classifier.classify(description)
            logger.debug(
                "Tier 3 evaluation complete: category=%s, confidence=%.2f, is_confident=%s",
                t3.category.value,
                t3.confidence,
                t3.is_confident,
            )
            if t3.is_confident and t3.confidence >= self.config.tier3_min_confidence:
                return CategorizationOutcome(
                    category=t3.category,
                    confidence=t3.confidence,
                    tier=3,
                    matched_rule=f"tier3:{t3.matched_anchor}",
                    needs_manual_review=False,
                )

        # Step 4: Tier 4 (LLM Fallback) - only if configured, enabled, and meets minimum length
        if (
            self.llm_fallback is not None
            and self.config.tier4_enabled
            and len(description) >= self.config.min_description_length_for_llm
        ):
            t4 = self.llm_fallback.categorize(description, channel=channel)
            logger.debug(
                "Tier 4 evaluation complete: category=%s, confidence=%.2f, is_confident=%s",
                t4.category.value,
                t4.confidence,
                t4.is_confident,
            )
            if t4.is_confident and t4.confidence >= self.config.tier4_min_confidence:
                return CategorizationOutcome(
                    category=t4.category,
                    confidence=t4.confidence,
                    tier=4,
                    matched_rule="tier4:llm",
                    needs_manual_review=False,
                    reasoning=t4.reasoning,
                )

        # Step 5: Exhausted -> OTHER tier 0, needs_manual_review=True
        logger.debug("All categorization tiers exhausted; returning unresolved outcome (tier=0)")
        return CategorizationOutcome(
            category=TransactionCategory.OTHER,
            confidence=0.0,
            tier=0,
            matched_rule=None,
            needs_manual_review=True,
        )
