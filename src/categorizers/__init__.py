"""Category rule engine and transaction categorization package.

Provides multi-tier transaction categorization:
- Tier 1: Deterministic YAML rule and regex engine (CategoryRuleEngine).
- Tier 2: Relational merchant knowledge graph & VPA lookup (DictionaryLookup).
- Tier 3: Local semantic embedding classification (LocalSemanticClassifier).
- Tier 4: Zero-PII structured LLM fallback (LLMFallbackCategorizer).
- Orchestrator: Cascading hybrid router (HybridRouter).
"""

from __future__ import annotations

from .dictionary_lookup import (
    DictionaryLookup,
    MerchantMatch,
)
from .hybrid_router import (
    CategorizationOutcome,
    HybridRouter,
    RouterConfig,
)
from .llm_fallback import (
    LLMCategorizationResult,
    LLMFallbackCategorizer,
)
from .local_embedding import (
    LocalSemanticClassifier,
    SemanticMatchResult,
)
from .pii_redactor import (
    redact_pii,
)
from .rules_engine import (
    CategorizationResult,
    CategoryRuleEngine,
    RuleDefinition,
)

__all__ = [
    "CategorizationOutcome",
    "CategorizationResult",
    "CategoryRuleEngine",
    "DictionaryLookup",
    "HybridRouter",
    "LLMCategorizationResult",
    "LLMFallbackCategorizer",
    "LocalSemanticClassifier",
    "MerchantMatch",
    "RouterConfig",
    "RuleDefinition",
    "SemanticMatchResult",
    "redact_pii",
]
