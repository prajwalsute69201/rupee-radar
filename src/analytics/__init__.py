"""Analytics module for recurring transactions, mandates, and cash flow intelligence."""

from __future__ import annotations

from .cadence_clusterer import CadenceClusterer, CadenceMatch, ClusterResult
from .metrics_calculator import AggregationConfig, MetricsCalculator
from .projections import (
    AnnualProjection,
    CategoryForecast,
    MonthlyForecast,
    ProjectionEngine,
)
from .rankings import (
    CategoryRanking,
    DistributionStats,
    MerchantRanking,
    MoMMover,
    RankingsEngine,
)
from .recurring_detector import MandateDetector, MandateRail, MandateSignal
from .refund_offsetter import RefundMatch, RefundOffsetter, RefundType
from .transfer_filter import TransferFilter, TransferMatch, TransferType
from .variance_classifier import VarianceClassifier, VarianceProfile, VarianceType

__all__ = [
    "AggregationConfig",
    "AnnualProjection",
    "CadenceClusterer",
    "CadenceMatch",
    "CategoryForecast",
    "CategoryRanking",
    "ClusterResult",
    "DistributionStats",
    "MandateDetector",
    "MandateRail",
    "MandateSignal",
    "MerchantRanking",
    "MetricsCalculator",
    "MoMMover",
    "MonthlyForecast",
    "ProjectionEngine",
    "RankingsEngine",
    "RefundMatch",
    "RefundOffsetter",
    "RefundType",
    "TransferFilter",
    "TransferMatch",
    "TransferType",
    "VarianceClassifier",
    "VarianceProfile",
    "VarianceType",
]
