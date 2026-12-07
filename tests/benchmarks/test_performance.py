"""Performance and scaling benchmark suite for RupeeRadar (gated by RUN_BENCHMARKS=1).

Uses stdlib ``time.perf_counter`` instead of ``pytest-benchmark`` to avoid adding an
external benchmark dependency while providing monotonic sub-millisecond elapsed timings
and straightforward pass/fail latency gates.
"""

from __future__ import annotations

import os
import time
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

if TYPE_CHECKING:
    from tests.integration.conftest import PipelineResult, PipelineRunner

pytestmark = [
    pytest.mark.benchmark,
    pytest.mark.skipif(
        os.getenv("RUN_BENCHMARKS") != "1" and not os.getenv("CI_PERFORMANCE"),
        reason="Performance benchmarks run only when RUN_BENCHMARKS=1",
    ),
]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CATEGORIES_CONFIG = _REPO_ROOT / "config" / "categories.yaml"


def _slice_csv_rows(source_csv: Path, target_dir: Path, row_count: int) -> Path:
    """Create a CSV subset preserving header/preamble lines plus the first ``row_count`` rows."""
    lines = source_csv.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    header_idx = next(i for i, line in enumerate(lines) if line.startswith("Date,"))
    subset = "".join(lines[: header_idx + 1] + lines[header_idx + 1 : header_idx + 1 + row_count])
    out_path = target_dir / f"subset_{row_count}.csv"
    out_path.write_text(subset, encoding="utf-8")
    return out_path


class TestPipelinePerformance:
    """End-to-end, per-stage, and linear-scaling benchmarks on ~1,000+ transactions."""

    def test_full_pipeline_1000_transactions_under_3s(
        self,
        large_statement_csv: Path,
        run_pipeline: PipelineRunner,
    ) -> None:
        """Warm up lazy imports/caches, then assert full 1,000+ txn pipeline completes < 3.0s."""
        # Mandatory warm-up run for YAML loading, regex compile, and rapidfuzz init
        run_pipeline(large_statement_csv)

        start = time.perf_counter()
        result = run_pipeline(large_statement_csv)
        elapsed = time.perf_counter() - start

        assert len(result.parse_result.transactions) >= 900
        assert elapsed < 3.0, (
            f"Pipeline took {elapsed:.2f}s for {len(result.parse_result.transactions)} tx "
            "(budget: 3.0s)"
        )

    def test_stage_breakdown_records_timings(
        self,
        large_statement_csv: Path,
    ) -> None:
        """Measure each pipeline stage individually and assert no single stage exceeds 60%."""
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

        parser = CSVParser()
        rule_engine = CategoryRuleEngine(_CATEGORIES_CONFIG)
        dictionary = DictionaryLookup()
        router = HybridRouter(rule_engine=rule_engine, dictionary_lookup=dictionary)
        resolver = MerchantResolver()
        transfer_filter = TransferFilter()
        refund_offsetter = RefundOffsetter()
        mandate_detector = MandateDetector()
        calculator = MetricsCalculator()
        rankings = RankingsEngine(top_n=10)
        fact_extractor = FactExtractor()
        template_gen = TemplateGenerator()

        # Warm-up parse + single categorization call
        _ = parser.parse(large_statement_csv)

        timings: dict[str, float] = {}

        t0 = time.perf_counter()
        parse_result = parser.parse(large_statement_csv)
        timings["parse"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        cleaned_meta = []
        for tx in parse_result.transactions:
            narration = clean_narration(tx.description)
            res = resolver.resolve(
                narration.counterparty or narration.cleaned,
                vpa=narration.vpa,
                channel=narration.channel,
            )
            merchant = (
                res.merchant.value
                if res.is_resolved and res.merchant is not None
                else (narration.counterparty or tx.merchant)
            )
            cleaned_meta.append((tx, narration, merchant))
        timings["clean_resolve"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        categorized: list[Transaction] = []
        for tx, narration, merchant in cleaned_meta:
            outcome = router.categorize(
                tx.description,
                channel=narration.channel,
                amount=tx.amount,
                vpa=narration.vpa,
            )
            cat = outcome.category
            if tx.amount > Decimal("0") and cat == TransactionCategory.OTHER:
                cat = TransactionCategory.INCOME
            categorized.append(tx.model_copy(update={"category": cat, "merchant": merchant}))
        timings["categorize"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        clean_txns = transfer_filter.filter_and_clean(categorized)
        refund_matches = refund_offsetter.offset(clean_txns)
        offset_txns = refund_offsetter.apply_offsets(clean_txns, refund_matches)
        timings["transfer_refund"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        _ = [mandate_detector.detect(tx.description) for tx in offset_txns]
        timings["recurring"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        monthly = calculator.calculate_all(offset_txns)
        _ = rankings.rank_merchants(offset_txns)
        _ = rankings.rank_categories(offset_txns)
        timings["metrics_rankings"] = time.perf_counter() - t0

        t0 = time.perf_counter()
        manifest = fact_extractor.extract(
            monthly=monthly,
            rankings=rankings,
            transactions=offset_txns,
            recurring_projections=[],
        )
        _ = template_gen.generate(manifest)
        timings["facts_insights"] = time.perf_counter() - t0

        total = sum(timings.values())
        breakdown = ", ".join(
            f"{stage}={dur * 1000:.1f}ms ({dur / total * 100:.1f}%)"
            for stage, dur in timings.items()
        )
        print(f"\nStage breakdown (total={total * 1000:.1f}ms): {breakdown}")

        assert total > 0.0
        for stage, dur in timings.items():
            share = dur / total
            assert share <= 0.60, f"Stage '{stage}' took {share:.1%} of total time ({breakdown})"

    def test_parse_stage_under_500ms(self, large_statement_csv: Path) -> None:
        """CSV parsing of 1,000+ rows completes in under 500ms."""
        from src.parsers.csv_parser import CSVParser

        parser = CSVParser()
        parser.parse(large_statement_csv)

        t0 = time.perf_counter()
        result = parser.parse(large_statement_csv)
        elapsed = time.perf_counter() - t0

        assert len(result.transactions) >= 900
        assert elapsed < 0.5, f"Parse took {elapsed * 1000:.1f}ms (budget: 500ms)"

    def test_categorize_stage_under_1s(self, large_statement_csv: Path) -> None:
        """Tier 1+2 HybridRouter categorization of 1,000+ rows completes in under 1.0s."""
        from src.categorizers.dictionary_lookup import DictionaryLookup
        from src.categorizers.hybrid_router import HybridRouter
        from src.categorizers.rules_engine import CategoryRuleEngine
        from src.cleaners.narration_cleaner import clean_narration
        from src.parsers.csv_parser import CSVParser

        transactions = CSVParser().parse(large_statement_csv).transactions
        router = HybridRouter(
            rule_engine=CategoryRuleEngine(_CATEGORIES_CONFIG),
            dictionary_lookup=DictionaryLookup(),
        )
        prepared = [(tx, clean_narration(tx.description)) for tx in transactions]

        # Warm-up first element
        first_tx, first_nar = prepared[0]
        router.categorize(
            first_tx.description,
            channel=first_nar.channel,
            amount=first_tx.amount,
            vpa=first_nar.vpa,
        )

        t0 = time.perf_counter()
        outcomes = [
            router.categorize(
                tx.description,
                channel=nar.channel,
                amount=tx.amount,
                vpa=nar.vpa,
            )
            for tx, nar in prepared
        ]
        elapsed = time.perf_counter() - t0

        assert len(outcomes) >= 900
        assert elapsed < 1.0, f"Categorize took {elapsed * 1000:.1f}ms (budget: 1000ms)"

    def test_metrics_stage_under_200ms(
        self,
        benchmark_pipeline_outputs: tuple[Path, PipelineResult],
    ) -> None:
        """MetricsCalculator + RankingsEngine on 1,000+ rows completes in under 200ms."""
        from src.analytics.metrics_calculator import MetricsCalculator
        from src.analytics.rankings import RankingsEngine

        _, result = benchmark_pipeline_outputs
        txns = result.offset_transactions
        calculator = MetricsCalculator()
        rankings = RankingsEngine(top_n=10)

        t0 = time.perf_counter()
        monthly = calculator.calculate_all(txns)
        _ = rankings.rank_merchants(txns)
        _ = rankings.rank_categories(txns)
        elapsed = time.perf_counter() - t0

        assert len(monthly) == 24
        assert elapsed < 0.2, f"Metrics+Rankings took {elapsed * 1000:.1f}ms (budget: 200ms)"

    def test_facts_and_insights_under_300ms(
        self,
        benchmark_pipeline_outputs: tuple[Path, PipelineResult],
    ) -> None:
        """FactExtractor + TemplateGenerator completes in under 300ms."""
        from src.analytics.rankings import RankingsEngine
        from src.insights.fact_extractor import FactExtractor
        from src.insights.template_generator import TemplateGenerator

        _, result = benchmark_pipeline_outputs
        extractor = FactExtractor()
        generator = TemplateGenerator()
        rankings = RankingsEngine(top_n=10)

        t0 = time.perf_counter()
        manifest = extractor.extract(
            monthly=result.monthly_metrics,
            rankings=rankings,
            transactions=result.offset_transactions,
            recurring_projections=[],
        )
        insights = generator.generate(manifest)
        elapsed = time.perf_counter() - t0

        assert len(insights) >= 3
        assert elapsed < 0.3, f"Facts+Insights took {elapsed * 1000:.1f}ms (budget: 300ms)"

    def test_pipeline_scales_linearly(
        self,
        large_statement_csv: Path,
        run_pipeline: PipelineRunner,
        tmp_path: Path,
    ) -> None:
        """Assert near-linear scaling: time(1000 rows) / time(250 rows) < 6.0 (catches O(n^2))."""
        csv_250 = _slice_csv_rows(large_statement_csv, tmp_path, 250)
        csv_500 = _slice_csv_rows(large_statement_csv, tmp_path, 500)
        csv_1000 = _slice_csv_rows(large_statement_csv, tmp_path, 1000)

        # Warm-up run
        run_pipeline(csv_250)

        timings: dict[int, float] = {}
        for size, path in ((250, csv_250), (500, csv_500), (1000, csv_1000)):
            t0 = time.perf_counter()
            res = run_pipeline(path)
            timings[size] = time.perf_counter() - t0
            assert len(res.parse_result.transactions) == size

        ratio = timings[1000] / max(timings[250], 1e-6)
        assert ratio < 6.0, (
            f"Superlinear scaling detected: t250={timings[250] * 1000:.1f}ms, "
            f"t500={timings[500] * 1000:.1f}ms, t1000={timings[1000] * 1000:.1f}ms "
            f"(ratio={ratio:.2f}x)"
        )


class TestUIRenderAndExportPerformance:
    """Benchmarks for UI-critical builders and CSV exporter without launching Streamlit."""

    def test_kpi_cards_render_under_100ms(
        self,
        benchmark_pipeline_outputs: tuple[Path, PipelineResult],
    ) -> None:
        """100 calls to KPICards.build_cards average < 1ms per call (< 100ms total)."""
        from src.ui.components.metrics_cards import KPICards

        _, result = benchmark_pipeline_outputs
        assert result.manifest is not None
        kpi = KPICards()
        # Warm-up first call
        kpi.build_cards(result.manifest)

        with patch("streamlit.columns"), patch("streamlit.metric"):
            t0 = time.perf_counter()
            for _ in range(100):
                cards = kpi.build_cards(result.manifest)
            total_ms = (time.perf_counter() - t0) * 1000.0

        assert len(cards) >= 3
        assert total_ms / 100.0 < 1.0, f"KPICards.build_cards avg={total_ms / 100:.3f}ms >= 1ms"
        assert total_ms < 100.0, f"100 KPICards calls took {total_ms:.1f}ms >= 100ms"

    def test_charts_build_under_200ms(
        self,
        benchmark_pipeline_outputs: tuple[Path, PipelineResult],
    ) -> None:
        """Plotly figure construction averages < 20ms per figure across 10 batches."""
        from src.ui.components.charts import ChartsComponent

        _, result = benchmark_pipeline_outputs
        charts = ChartsComponent()
        # Warm-up
        charts.build_spending_trend_figure(result.monthly_metrics)

        with patch("streamlit.plotly_chart"):
            t0 = time.perf_counter()
            for _ in range(10):
                charts.build_spending_trend_figure(result.monthly_metrics)
                charts.build_category_breakdown_figure(result.top_categories)
                charts.build_top_merchants_figure(result.top_merchants)
            total_ms = (time.perf_counter() - t0) * 1000.0

        avg_per_figure_ms = total_ms / 30.0
        assert avg_per_figure_ms < 20.0, (
            f"Plotly figure build avg={avg_per_figure_ms:.2f}ms >= 20ms"
        )

    def test_transaction_table_dataframe_under_100ms(
        self,
        benchmark_pipeline_outputs: tuple[Path, PipelineResult],
    ) -> None:
        """Building scrubbed 1,000+ row DataFrame for st.data_editor takes < 100ms."""
        from src.ui.components.transaction_table import TransactionTable

        _, result = benchmark_pipeline_outputs
        table = TransactionTable()

        with patch("streamlit.data_editor"):
            t0 = time.perf_counter()
            df = table._build_dataframe(result.offset_transactions)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert len(df) == len(result.offset_transactions)
        assert elapsed_ms < 100.0, f"DataFrame + PII scrub took {elapsed_ms:.1f}ms (budget: 100ms)"

    def test_export_csv_under_200ms(
        self,
        benchmark_pipeline_outputs: tuple[Path, PipelineResult],
    ) -> None:
        """Exporting 1,000+ scrubbed transactions via CSVExporter completes in < 200ms."""
        from src.reporting.csv_exporter import CSVExporter

        _, result = benchmark_pipeline_outputs
        exporter = CSVExporter()

        t0 = time.perf_counter()
        export_result = exporter.export(result.offset_transactions)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert export_result.is_success is True
        assert elapsed_ms < 200.0, f"CSV export took {elapsed_ms:.1f}ms (budget: 200ms)"


def test_print_performance_summary(
    large_statement_csv: Path,
    run_pipeline: PipelineRunner,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Diagnostic summary test printing latency and throughput under pytest -s."""
    run_pipeline(large_statement_csv)

    t0 = time.perf_counter()
    result = run_pipeline(large_statement_csv)
    elapsed = time.perf_counter() - t0
    tx_count = len(result.parse_result.transactions)

    with capsys.disabled():
        print("\n=== Performance Summary ===")
        print(f"Transactions: {tx_count}")
        print(f"Total time: {elapsed * 1000:.1f}ms")
        print(f"Per transaction: {elapsed * 1000 / tx_count:.2f}ms")
        print(f"Insights generated: {len(result.insights)}")
        print("============================")
