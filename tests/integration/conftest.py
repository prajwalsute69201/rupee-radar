"""Integration test fixtures and deterministic end-to-end pipeline runner."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import pytest
from pydantic import BaseModel, ConfigDict

from src.analytics.metrics_calculator import MetricsCalculator
from src.analytics.rankings import CategoryRanking, MerchantRanking, RankingsEngine
from src.analytics.recurring_detector import MandateDetector, MandateSignal
from src.analytics.refund_offsetter import RefundMatch, RefundOffsetter
from src.analytics.transfer_filter import TransferFilter, TransferMatch
from src.categorizers.dictionary_lookup import DictionaryLookup
from src.categorizers.hybrid_router import HybridRouter
from src.categorizers.rules_engine import CategoryRuleEngine
from src.cleaners.narration_cleaner import clean_narration
from src.entity_resolution.resolver import MerchantResolver
from src.insights.fact_extractor import FactExtractor, FactManifest
from src.insights.template_generator import TemplateGenerator
from src.models.insights import Insight
from src.models.metrics import MonthlyMetrics
from src.models.transaction import Transaction, TransactionCategory
from src.parsers.base import ParseResult
from src.parsers.csv_parser import CSVParser

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CATEGORIES_CONFIG = _REPO_ROOT / "config" / "categories.yaml"
_SYNTHETIC_DIR = _REPO_ROOT / "data" / "synthetic_samples"


class PipelineResult(BaseModel):
    """Frozen snapshot of intermediate and final outputs across every pipeline stage."""

    model_config = ConfigDict(frozen=True)

    parse_result: ParseResult
    categorized: list[Transaction]
    transfer_matches: list[TransferMatch]
    clean_transactions: list[Transaction]
    refund_matches: list[RefundMatch]
    offset_transactions: list[Transaction]
    recurring_signals: list[MandateSignal]
    monthly_metrics: list[MonthlyMetrics]
    top_merchants: list[MerchantRanking]
    top_categories: list[CategoryRanking]
    manifest: FactManifest | None
    insights: list[Insight]


@pytest.fixture
def synthetic_samples_dir() -> Path:
    """Return the path to the curated golden fixtures directory."""
    return _SYNTHETIC_DIR


@pytest.fixture
def ground_truth_labels() -> dict[str, Any]:
    """Load the curated ground truth benchmark labels JSON."""
    labels_path = _SYNTHETIC_DIR / "ground_truth_labels.json"
    return dict(json.loads(labels_path.read_text(encoding="utf-8")))


class PipelineRunner(Protocol):
    """Typed callable protocol for the integration pipeline runner fixture."""

    def __call__(
        self,
        csv_path: Path,
        *,
        card_accounts_linked: bool = True,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> PipelineResult: ...


@pytest.fixture
def run_pipeline() -> PipelineRunner:
    """Return a deterministic, offline end-to-end CSV pipeline runner.

    Pipeline stage order is fixed by contract:
    1. Parse CSV -> 2. Clean narration & resolve merchant ->
    3. Categorize (Tier 1 + Tier 2 only; Tier 3 & Tier 4 disabled) ->
    4. Filter internal transfers & CC payments -> 5. Offset refunds ->
    6. Detect recurring mandate signals -> 7. Calculate monthly metrics ->
    8. Compute category & merchant rankings -> 9. Extract fact manifest ->
    10. Generate deterministic template insights.
    """

    def _run(
        csv_path: Path,
        *,
        card_accounts_linked: bool = True,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> PipelineResult:
        # 1. Parse
        parser = CSVParser()
        parse_result = parser.parse(csv_path)

        # 2. Clean narration & resolve merchant identities + 3. Categorize (Tier 1 + Tier 2)
        rule_engine = CategoryRuleEngine(_CATEGORIES_CONFIG)
        dictionary = DictionaryLookup()
        router = HybridRouter(
            rule_engine=rule_engine,
            dictionary_lookup=dictionary,
            semantic_classifier=None,  # Tier 3 skipped for offline determinism
            llm_fallback=None,  # Tier 4 skipped for offline determinism
        )
        resolver = MerchantResolver()

        categorized: list[Transaction] = []
        for tx in parse_result.transactions:
            narration = clean_narration(tx.description)
            resolution = resolver.resolve(
                narration.counterparty or narration.cleaned,
                vpa=narration.vpa,
                channel=narration.channel,
            )
            merchant = (
                resolution.merchant.value
                if resolution.is_resolved and resolution.merchant is not None
                else (narration.counterparty or tx.merchant)
            )
            outcome = router.categorize(
                tx.description,
                channel=narration.channel,
                amount=tx.amount,
                vpa=narration.vpa,
            )
            category = outcome.category
            if tx.amount > Decimal("0") and category == TransactionCategory.OTHER:
                category = TransactionCategory.INCOME

            categorized.append(
                tx.model_copy(
                    update={
                        "category": category,
                        "merchant": merchant,
                    }
                )
            )

        # 4. Transfer filter
        transfer_filter = TransferFilter(card_accounts_linked=card_accounts_linked)
        transfer_matches = transfer_filter.filter(categorized)
        clean_transactions = transfer_filter.filter_and_clean(categorized)

        # 5. Refund offsetter
        refund_offsetter = RefundOffsetter()
        refund_matches = refund_offsetter.offset(clean_transactions)
        offset_transactions = refund_offsetter.apply_offsets(clean_transactions, refund_matches)

        # 6. Recurring mandate detection
        mandate_detector = MandateDetector()
        signals = [mandate_detector.detect(tx.description) for tx in offset_transactions]
        recurring_signals = [s for s in signals if s.is_detected]

        # 7. Metrics
        calculator = MetricsCalculator()
        monthly_metrics = calculator.calculate_all(offset_transactions)

        # 8. Rankings
        rankings = RankingsEngine(top_n=10)
        top_merchants = rankings.rank_merchants(offset_transactions)
        top_categories = rankings.rank_categories(offset_transactions)

        # 9. Facts (FactExtractor requires non-empty monthly metrics)
        manifest: FactManifest | None = None
        insights: list[Insight] = []
        if monthly_metrics:
            fact_extractor = FactExtractor()
            manifest = fact_extractor.extract(
                monthly=monthly_metrics,
                rankings=rankings,
                transactions=offset_transactions,
                recurring_projections=[],
                period_start=period_start,
                period_end=period_end,
            )

            # 10. Template insights
            template_gen = TemplateGenerator()
            insights = template_gen.generate(manifest)

        return PipelineResult(
            parse_result=parse_result,
            categorized=categorized,
            transfer_matches=transfer_matches,
            clean_transactions=clean_transactions,
            refund_matches=refund_matches,
            offset_transactions=offset_transactions,
            recurring_signals=recurring_signals,
            monthly_metrics=monthly_metrics,
            top_merchants=top_merchants,
            top_categories=top_categories,
            manifest=manifest,
            insights=insights,
        )

    return _run
