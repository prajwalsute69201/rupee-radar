"""Rule-based deterministic template generator for personal finance insights.

This module evaluates a FactManifest against a battery of auditable financial heuristics
to produce deterministic, parameter-free Insight objects without invoking any LLM.

Architectural Role (Tier 1 Insight Engine):
The FactManifest already pre-computes all quantitative metrics (top categories, movers,
HHI, distributions). Many high-value observations are factual restatements of these metrics
(e.g., "DINING is your top category at ₹18,000 (36.0% of spending)"). Templating them directly
guarantees:
- Zero LLM Hallucinations: 100% mathematical fidelity.
- Idempotency & Reproducibility: Byte-for-byte identical output for the same manifest.
- Stable Deduplication IDs: SHA-256 hashes of (rule, period, subject) enable persistent deduplication.
- Zero Latency & Cost: Instant execution without external network or token overhead.
"""

from __future__ import annotations

import calendar
import hashlib
from abc import ABC, abstractmethod
from collections import defaultdict
from decimal import Decimal
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from src.cleaners.currency import format_inr
from src.insights.fact_extractor import FactManifest
from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory


def _format_currency(amount: Decimal) -> str:
    """Format currency using Indian numbering system with ₹ symbol.

    Drops paisa for amounts >= ₹1,000 or whole rupee amounts for visual clarity;
    includes paisa for fractional amounts < ₹1,000.
    """
    abs_amount = abs(amount)
    has_fraction = abs_amount % Decimal("1") != Decimal("0")
    use_paisa = abs_amount < Decimal("1000") and has_fraction
    return format_inr(amount, include_symbol=True, paisa=use_paisa)


def _make_insight_id(rule_name: str, manifest: FactManifest, subject: str) -> str:
    """Generate a stable 16-character SHA-256 identifier for deduplication."""
    raw_key = (
        f"{rule_name}|{manifest.period_start.isoformat()}|"
        f"{manifest.period_end.isoformat()}|{subject}"
    )
    return hashlib.sha256(raw_key.encode()).hexdigest()[:16]


class GeneratorConfig(BaseModel):
    """Configurable thresholds governing rule-based insight generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    top_category_min_percentage: float = Field(
        default=25.0,
        ge=0.0,
        le=100.0,
        description="Minimum spending share required to highlight top category dominance",
    )
    mom_mover_min_absolute_change: Decimal = Field(
        default=Decimal("1000"),
        description="Minimum absolute rupee change required to flag a MoM mover",
    )
    mom_mover_min_percentage_change: float = Field(
        default=20.0,
        ge=0.0,
        description="Minimum percentage shift required to flag a MoM mover",
    )
    concentration_hhi_threshold: float = Field(
        default=2500.0,
        ge=0.0,
        le=10000.0,
        description="HHI threshold indicating high merchant spending concentration",
    )
    recurring_share_warning_threshold: float = Field(
        default=40.0,
        ge=0.0,
        le=100.0,
        description="Warning threshold for recurring share of annualized expenses",
    )
    unknown_merchant_warning_threshold: float = Field(
        default=10.0,
        ge=0.0,
        le=100.0,
        description="Warning threshold for percentage of spending with unknown merchants",
    )
    max_insights_per_category: int = Field(
        default=2,
        ge=1,
        description="Maximum number of insights emitted for any single category",
    )


class InsightRule(ABC):
    """Abstract base class for deterministic financial insight rules."""

    name: ClassVar[str]

    @abstractmethod
    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        """Evaluate the rule against pre-computed facts and return zero or more insights."""


class TopCategoryRule(InsightRule):
    """Highlights dominant spending in the top expense category."""

    name: ClassVar[str] = "top_category"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if not manifest.top_categories:
            return []

        top_cat = manifest.top_categories[0]
        if top_cat.percentage_of_total >= config.top_category_min_percentage:
            cat_name = top_cat.category.value
            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, cat_name),
                    severity=InsightSeverity.INFO,
                    title=f"Top category: {cat_name}",
                    message=(
                        f"{cat_name} is your largest expense category at "
                        f"{_format_currency(top_cat.total_amount)} "
                        f"({top_cat.percentage_of_total:.1f}% of spending)."
                    ),
                    category=top_cat.category,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={
                        "category": cat_name,
                        "total_amount": float(top_cat.total_amount),
                        "percentage": top_cat.percentage_of_total,
                    },
                )
            ]
        return []


class TopMerchantRule(InsightRule):
    """Identifies the single highest spending merchant."""

    name: ClassVar[str] = "top_merchant"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if not manifest.top_merchants:
            return []

        top_m = manifest.top_merchants[0]
        return [
            Insight(
                id=_make_insight_id(self.name, manifest, top_m.merchant),
                severity=InsightSeverity.INFO,
                title=f"Top merchant: {top_m.merchant}",
                message=(
                    f"Your top merchant is {top_m.merchant} at "
                    f"{_format_currency(top_m.total_amount)} across "
                    f"{top_m.transaction_count} transactions."
                ),
                category=top_m.category,
                period_start=manifest.period_start,
                period_end=manifest.period_end,
                metadata={
                    "merchant": top_m.merchant,
                    "category": top_m.category.value,
                    "total_amount": float(top_m.total_amount),
                    "transaction_count": top_m.transaction_count,
                },
            )
        ]


class ConcentrationRule(InsightRule):
    """Flags high merchant spending concentration using HHI."""

    name: ClassVar[str] = "concentration_hhi"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if manifest.merchant_hhi >= config.concentration_hhi_threshold:
            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, "overall"),
                    severity=InsightSeverity.WARNING,
                    title="High merchant concentration",
                    message=(
                        "Your spending is highly concentrated — your top merchants "
                        f"account for most of your expenses (HHI: {manifest.merchant_hhi:.0f})."
                    ),
                    category=None,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={
                        "merchant_hhi": manifest.merchant_hhi,
                        "hhi_interpretation": manifest.hhi_interpretation,
                    },
                )
            ]
        return []


class MoMGrowthRule(InsightRule):
    """Highlights material month-over-month increases or newly emerged spending categories."""

    name: ClassVar[str] = "mom_growth"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        insights: list[Insight] = []

        for mover in manifest.mom_movers:
            if mover.direction != "up":
                continue

            curr_month_name = calendar.month_name[mover.current_month]
            cat_name = mover.category.value

            if mover.percentage_change is not None:
                if (
                    mover.absolute_change >= config.mom_mover_min_absolute_change
                    and mover.percentage_change >= config.mom_mover_min_percentage_change
                ):
                    prev_month_idx = 12 if mover.current_month == 1 else mover.current_month - 1
                    prev_month_name = calendar.month_name[prev_month_idx]
                    insights.append(
                        Insight(
                            id=_make_insight_id(self.name, manifest, cat_name),
                            severity=InsightSeverity.INFO,
                            title=f"Spending surge in {cat_name}",
                            message=(
                                f"{cat_name} spending rose {mover.percentage_change:.1f}% "
                                f"from {prev_month_name} to {curr_month_name} "
                                f"({_format_currency(mover.previous_month_total)} → "
                                f"{_format_currency(mover.current_month_total)})."
                            ),
                            category=mover.category,
                            period_start=manifest.period_start,
                            period_end=manifest.period_end,
                            metadata={
                                "category": cat_name,
                                "percentage_change": mover.percentage_change,
                                "absolute_change": float(mover.absolute_change),
                            },
                        )
                    )
            elif mover.current_month_total > Decimal("0"):
                insights.append(
                    Insight(
                        id=_make_insight_id(self.name, manifest, f"{cat_name}_new"),
                        severity=InsightSeverity.INFO,
                        title=f"New spending category: {cat_name}",
                        message=(
                            f"{cat_name} appeared as a new category in {curr_month_name} "
                            f"({_format_currency(mover.current_month_total)})."
                        ),
                        category=mover.category,
                        period_start=manifest.period_start,
                        period_end=manifest.period_end,
                        metadata={
                            "category": cat_name,
                            "current_month_total": float(mover.current_month_total),
                            "is_new": True,
                        },
                    )
                )

        return insights


class MoMDeclineRule(InsightRule):
    """Recognizes material month-over-month reductions in expenditure."""

    name: ClassVar[str] = "mom_decline"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        insights: list[Insight] = []

        for mover in manifest.mom_movers:
            if mover.direction != "down" or mover.percentage_change is None:
                continue

            if (
                abs(mover.absolute_change) >= config.mom_mover_min_absolute_change
                and abs(mover.percentage_change) >= config.mom_mover_min_percentage_change
            ):
                cat_name = mover.category.value
                prev_month_idx = 12 if mover.current_month == 1 else mover.current_month - 1
                prev_month_name = calendar.month_name[prev_month_idx]
                curr_month_name = calendar.month_name[mover.current_month]

                insights.append(
                    Insight(
                        id=_make_insight_id(self.name, manifest, cat_name),
                        severity=InsightSeverity.INFO,
                        title=f"Spending reduction in {cat_name}",
                        message=(
                            f"{cat_name} spending fell {abs(mover.percentage_change):.1f}% "
                            f"from {prev_month_name} to {curr_month_name}."
                        ),
                        category=mover.category,
                        period_start=manifest.period_start,
                        period_end=manifest.period_end,
                        metadata={
                            "category": cat_name,
                            "percentage_change": mover.percentage_change,
                            "absolute_change": float(mover.absolute_change),
                        },
                    )
                )

        return insights


class NetCashflowRule(InsightRule):
    """Evaluates net savings rate or flags deficit cashflow."""

    name: ClassVar[str] = "net_cashflow"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if manifest.net_cashflow < Decimal("0"):
            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, "deficit"),
                    severity=InsightSeverity.CRITICAL,
                    title="Negative net cashflow",
                    message=(
                        f"You spent {_format_currency(abs(manifest.net_cashflow))} "
                        "more than you earned in this period."
                    ),
                    category=None,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={
                        "net_cashflow": float(manifest.net_cashflow),
                        "total_income": float(manifest.total_income),
                        "total_expenses": float(manifest.total_expenses),
                    },
                )
            ]
        elif manifest.net_cashflow > Decimal("0"):
            if manifest.total_income > Decimal("0"):
                savings_rate = float(
                    (manifest.net_cashflow * Decimal("100")) / manifest.total_income
                )
                msg = (
                    f"You saved {_format_currency(manifest.net_cashflow)} "
                    f"({savings_rate:.1f}% of income) in this period."
                )
            else:
                savings_rate = 0.0
                msg = f"You saved {_format_currency(manifest.net_cashflow)} in this period."

            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, "surplus"),
                    severity=InsightSeverity.INFO,
                    title="Positive savings rate",
                    message=msg,
                    category=None,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={
                        "net_cashflow": float(manifest.net_cashflow),
                        "savings_rate": savings_rate,
                    },
                )
            ]
        return []


class RecurringShareRule(InsightRule):
    """Warns if fixed recurring commitments consume an excessive share of expenses."""

    name: ClassVar[str] = "recurring_share"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if manifest.recurring_share_of_expenses >= config.recurring_share_warning_threshold:
            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, "recurring"),
                    severity=InsightSeverity.WARNING,
                    title="High recurring commitments",
                    message=(
                        f"Recurring commitments account for {manifest.recurring_share_of_expenses:.1f}% "
                        f"of your expenses ({_format_currency(manifest.recurring_annualized_total)}/year)."
                    ),
                    category=None,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={
                        "recurring_share": manifest.recurring_share_of_expenses,
                        "annualized_total": float(manifest.recurring_annualized_total),
                    },
                )
            ]
        return []


class UnknownMerchantRule(InsightRule):
    """Warns if a material percentage of spending lacks merchant attribution."""

    name: ClassVar[str] = "unknown_merchant"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if manifest.unknown_merchant_percentage >= config.unknown_merchant_warning_threshold:
            unknown_amount = (
                manifest.total_expenses
                * Decimal(str(manifest.unknown_merchant_percentage))
                / Decimal("100")
            ).quantize(Decimal("0.01"))
            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, "unknown"),
                    severity=InsightSeverity.WARNING,
                    title="Unattributed merchant spending",
                    message=(
                        f"{manifest.unknown_merchant_percentage:.1f}% of your spending "
                        f"({_format_currency(unknown_amount)}) is not attributed to a known "
                        "merchant — consider improving categorization."
                    ),
                    category=None,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={
                        "unknown_merchant_percentage": manifest.unknown_merchant_percentage,
                        "unknown_amount": float(unknown_amount),
                    },
                )
            ]
        return []


class DistributionOutlierRule(InsightRule):
    """Detects substantial outlier transactions compared to median spending."""

    name: ClassVar[str] = "distribution_outlier"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        dist = manifest.distribution
        if dist.count > 0 and dist.median > Decimal("0"):
            if dist.max > Decimal("5") * dist.median:
                multiple = int(dist.max / dist.median)
                return [
                    Insight(
                        id=_make_insight_id(self.name, manifest, "outlier"),
                        severity=InsightSeverity.INFO,
                        title="High transaction outlier detected",
                        message=(
                            f"Your largest transaction ({_format_currency(dist.max)}) "
                            f"is {multiple}x your median transaction ({_format_currency(dist.median)})."
                        ),
                        category=None,
                        period_start=manifest.period_start,
                        period_end=manifest.period_end,
                        metadata={
                            "max_amount": float(dist.max),
                            "median_amount": float(dist.median),
                            "multiple": multiple,
                        },
                    )
                ]
        return []


class PartialMonthRule(InsightRule):
    """Alerts users that data boundaries cover partial calendar months."""

    name: ClassVar[str] = "partial_month"

    def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
        if manifest.has_partial_months:
            return [
                Insight(
                    id=_make_insight_id(self.name, manifest, "partial_month"),
                    severity=InsightSeverity.INFO,
                    title="Partial month coverage",
                    message="This report covers a partial month — totals may be understated.",
                    category=None,
                    period_start=manifest.period_start,
                    period_end=manifest.period_end,
                    metadata={"has_partial_months": True},
                )
            ]
        return []


DEFAULT_RULES: list[InsightRule] = [
    TopCategoryRule(),
    TopMerchantRule(),
    ConcentrationRule(),
    MoMGrowthRule(),
    MoMDeclineRule(),
    NetCashflowRule(),
    RecurringShareRule(),
    UnknownMerchantRule(),
    DistributionOutlierRule(),
    PartialMonthRule(),
]


class TemplateGenerator:
    """Orchestrates deterministic rule evaluation and insight generation from a FactManifest."""

    def __init__(
        self,
        config: GeneratorConfig | None = None,
        rules: list[InsightRule] | None = None,
    ) -> None:
        """Initialize TemplateGenerator.

        Args:
            config: Optional GeneratorConfig overriding default thresholds.
            rules: Optional list of InsightRule instances. Defaults to all 10 standard rules.
        """
        self.config = config if config is not None else GeneratorConfig()
        self.rules = rules if rules is not None else list(DEFAULT_RULES)

    def generate(self, manifest: FactManifest) -> list[Insight]:
        """Generate deterministic, sorted, and capped insights from a FactManifest.

        Args:
            manifest: Evaluated FactManifest from Task 6.1.

        Returns:
            List of Insight objects sorted by severity, category, and ID.
            Returns empty list if manifest is not usable (zero expenses).
        """
        # Step 0: Reject empty or unusable manifests
        if not manifest.is_usable:
            return []

        # Step 1: Run all rules
        raw_insights: list[Insight] = []
        for rule in self.rules:
            raw_insights.extend(rule.evaluate(manifest, self.config))

        # Step 2: Enforce per-category capping
        # Category-agnostic insights (category=None) are exempt from per-category caps
        category_groups: dict[TransactionCategory, list[Insight]] = defaultdict(list)
        uncategorized: list[Insight] = []

        def severity_order(s: InsightSeverity) -> int:
            if s == InsightSeverity.CRITICAL:
                return 0
            if s == InsightSeverity.WARNING:
                return 1
            return 2

        for ins in raw_insights:
            if ins.category is None:
                uncategorized.append(ins)
            else:
                category_groups[ins.category].append(ins)

        capped_insights: list[Insight] = list(uncategorized)
        for _cat, ins_list in category_groups.items():
            # Sort category insights by severity descending (CRITICAL first)
            ins_list.sort(key=lambda x: (severity_order(x.severity), x.id))
            capped_insights.extend(ins_list[: self.config.max_insights_per_category])

        # Step 3: Sort all insights deterministically
        capped_insights.sort(
            key=lambda x: (
                severity_order(x.severity),
                x.category.value if x.category else "",
                x.id,
            )
        )

        return capped_insights

    def generate_metadata(self, manifest: FactManifest) -> dict[str, str | int | float | bool]:
        """Produce a flat metadata dictionary for logging, auditing, and LLM context."""
        return {
            "period_start": manifest.period_start.isoformat(),
            "period_end": manifest.period_end.isoformat(),
            "months_covered": manifest.months_covered,
            "total_income": float(manifest.total_income),
            "total_expenses": float(manifest.total_expenses),
            "net_cashflow": float(manifest.net_cashflow),
            "merchant_hhi": manifest.merchant_hhi,
            "hhi_interpretation": manifest.hhi_interpretation,
            "recurring_count": manifest.recurring_count,
            "recurring_share": manifest.recurring_share_of_expenses,
            "unknown_merchant_percentage": manifest.unknown_merchant_percentage,
            "has_partial_months": manifest.has_partial_months,
            "is_usable": manifest.is_usable,
        }
