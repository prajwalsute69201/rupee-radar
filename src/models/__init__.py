"""Canonical data models package.

Re-exports public schemas and enums used across parsers, metric calculators,
recurring detection engines, and insight synthesizers.
"""

from __future__ import annotations

from .insights import Insight, InsightSeverity
from .metrics import CategoryBreakdown, MonthlyMetrics
from .recurring import Frequency, RecurringTransaction
from .transaction import Transaction, TransactionCategory

__all__ = [
    "CategoryBreakdown",
    "Frequency",
    "Insight",
    "InsightSeverity",
    "MonthlyMetrics",
    "RecurringTransaction",
    "Transaction",
    "TransactionCategory",
]
