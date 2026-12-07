"""Performance benchmark fixtures for multi-year transaction scale testing."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from tests.integration.conftest import PipelineResult, PipelineRunner

pytest_plugins = ["tests.integration.conftest"]


@pytest.fixture(scope="session")
def large_statement_csv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Generate a deterministic 24-month synthetic CSV statement (~1,140 transactions)."""
    from data.generator.generate_synthetic_data import generate_statement
    from data.generator.profiles.salaried_urban import PROFILE

    profile = PROFILE.model_copy(update={"months": 24, "seed": 42})
    stmt = generate_statement(profile)
    assert stmt.row_count >= 900, f"Expected >=900 rows, got {stmt.row_count}"

    path = tmp_path_factory.mktemp("benchmark") / "large.csv"
    path.write_text(stmt.csv_content, encoding="utf-8")
    return path


@pytest.fixture(scope="session")
def benchmark_pipeline_outputs(
    large_statement_csv: Path,
) -> tuple[Path, PipelineResult]:
    """Run the offline pipeline once per session for UI/export rendering benchmarks."""
    from decimal import Decimal

    from src.analytics.metrics_calculator import MetricsCalculator
    from src.analytics.rankings import RankingsEngine
    from src.analytics.recurring_detector import MandateDetector
    from src.analytics.refund_offsetter import RefundOffsetter
    from src.analytics.transfer_filter import TransferFilter
    from src.categorizers.dictionary_lookup import DictionaryLookup
    from src.categorizers.hybrid_router import HybridRouter
    from src.categorizers.rules_engine import CategoryRuleEngine
    from src.cleaners.narration_cleaner import clean_narration
    from src.entity_resolution.resolver import MerchantResolver
    from src.insights.fact_extractor import FactExtractor
    from src.insights.template_generator import TemplateGenerator
    from src.models.transaction import Transaction, TransactionCategory
    from src.parsers.csv_parser import CSVParser
    from tests.integration.conftest import PipelineResult

    repo_root = Path(__file__).resolve().parents[2]
    parse_result = CSVParser().parse(large_statement_csv)
    rule_engine = CategoryRuleEngine(repo_root / "config" / "categories.yaml")
    dictionary = DictionaryLookup()
    router = HybridRouter(
        rule_engine=rule_engine,
        dictionary_lookup=dictionary,
        semantic_classifier=None,
        llm_fallback=None,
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
        categorized.append(tx.model_copy(update={"category": category, "merchant": merchant}))

    transfer_filter = TransferFilter()
    transfer_matches = transfer_filter.filter(categorized)
    clean_transactions = transfer_filter.filter_and_clean(categorized)
    refund_offsetter = RefundOffsetter()
    refund_matches = refund_offsetter.offset(clean_transactions)
    offset_transactions = refund_offsetter.apply_offsets(clean_transactions, refund_matches)
    signals = [MandateDetector().detect(tx.description) for tx in offset_transactions]
    recurring_signals = [s for s in signals if s.is_detected]
    monthly_metrics = MetricsCalculator().calculate_all(offset_transactions)
    rankings = RankingsEngine(top_n=10)
    top_merchants = rankings.rank_merchants(offset_transactions)
    top_categories = rankings.rank_categories(offset_transactions)
    manifest = FactExtractor().extract(
        monthly=monthly_metrics,
        rankings=rankings,
        transactions=offset_transactions,
        recurring_projections=[],
    )
    insights = TemplateGenerator().generate(manifest)

    result = PipelineResult(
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
    return large_statement_csv, result


__all__ = ["PipelineRunner"]
