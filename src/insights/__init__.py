"""RupeeRadar insights generation layer."""

from src.insights.fact_extractor import FactExtractor, FactManifest
from src.insights.narrative_generator import (
    NarrativeConfig,
    NarrativeGenerator,
    NarrativeResult,
)
from src.insights.numeric_verifier import (
    NumericClaim,
    NumericVerifier,
    VerificationResult,
)
from src.insights.template_generator import (
    ConcentrationRule,
    DistributionOutlierRule,
    GeneratorConfig,
    InsightRule,
    MoMDeclineRule,
    MoMGrowthRule,
    NetCashflowRule,
    PartialMonthRule,
    RecurringShareRule,
    TemplateGenerator,
    TopCategoryRule,
    TopMerchantRule,
    UnknownMerchantRule,
)

__all__ = [
    "ConcentrationRule",
    "DistributionOutlierRule",
    "FactExtractor",
    "FactManifest",
    "GeneratorConfig",
    "InsightRule",
    "MoMDeclineRule",
    "MoMGrowthRule",
    "NarrativeConfig",
    "NarrativeGenerator",
    "NarrativeResult",
    "NetCashflowRule",
    "NumericClaim",
    "NumericVerifier",
    "PartialMonthRule",
    "RecurringShareRule",
    "TemplateGenerator",
    "TopCategoryRule",
    "TopMerchantRule",
    "UnknownMerchantRule",
    "VerificationResult",
]
