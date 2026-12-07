"""End-to-end integration tests exercising the full deterministic analytics pipeline."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from src.analytics.recurring_detector import MandateRail
from src.analytics.refund_offsetter import RefundType
from src.analytics.transfer_filter import TransferType
from src.models.insights import InsightSeverity

from .conftest import PipelineResult

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SYNTHETIC_DIR = _REPO_ROOT / "data" / "synthetic_samples"
_GROUND_TRUTH_PATH = _SYNTHETIC_DIR / "ground_truth_labels.json"


def _load_ground_truth_csv_cases() -> list[tuple[str, list[dict[str, Any]]]]:
    """Load CSV fixture paths and transaction labels that contain high-confidence labels."""
    data = json.loads(_GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    cases: list[tuple[str, list[dict[str, Any]]]] = []
    for fixture_rel, fixture_entry in data["fixtures"].items():
        if not fixture_rel.startswith("csv/"):
            continue
        tx_labels = fixture_entry["transactions"]
        if any(label["label_confidence"] == "high" for label in tx_labels):
            cases.append((fixture_rel, tx_labels))
    return cases


class TestE2EPipeline:
    """Stage-by-stage and end-to-end contract checks on the baseline simple_valid.csv fixture."""

    def test_parse_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """Parsed transaction count and zero errors match expected/simple_valid.json."""
        expected = json.loads(
            (synthetic_samples_dir / "expected" / "simple_valid.json").read_text(encoding="utf-8")
        )
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert result.parse_result.error_count == expected["expected"]["error_count"] == 0
        assert (
            len(result.parse_result.transactions) == expected["expected"]["transaction_count"] == 5
        )

    def test_categorization_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
        ground_truth_labels: dict[str, Any],
    ) -> None:
        """Tier 1+2 categorization achieves >= 90% accuracy against ground truth labels."""
        labels = ground_truth_labels["fixtures"]["csv/simple_valid.csv"]["transactions"]
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        matches = sum(
            1
            for label in labels
            if result.categorized[label["transaction_index"]].category.value
            == label["expected_category"]
        )
        accuracy = matches / len(labels)
        assert accuracy >= 0.90

    def test_transfer_filter_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """simple_valid.csv has no transfers; all rows remain NOT_TRANSFER and retained."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert len(result.transfer_matches) == len(result.parse_result.transactions)
        assert all(m.transfer_type == TransferType.NOT_TRANSFER for m in result.transfer_matches)
        assert len(result.clean_transactions) == len(result.parse_result.transactions)

    def test_refund_offset_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """simple_valid.csv has no refunds; all clean transactions pass through unaltered."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert all(m.refund_type == RefundType.NOT_REFUND for m in result.refund_matches)
        assert len(result.offset_transactions) == len(result.clean_transactions)

    def test_recurring_detection_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """NACH mandate row in simple_valid.csv yields at least one NACH mandate signal."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert len(result.recurring_signals) >= 1
        assert any(s.rail == MandateRail.NACH for s in result.recurring_signals)

    def test_metrics_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """MonthlyMetrics aggregates match fixture inflows/outflows and validated cashflow."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert len(result.monthly_metrics) > 0
        total_expenses = sum((m.total_expenses for m in result.monthly_metrics), Decimal("0.00"))
        total_income = sum((m.total_income for m in result.monthly_metrics), Decimal("0.00"))
        assert total_income == Decimal("85000.00")
        assert total_expenses == Decimal("5450.00")
        for m in result.monthly_metrics:
            assert m.net_cashflow == m.total_income - m.total_expenses

    def test_rankings_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """Category and merchant rankings sort descending and sum to 100.0%."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        cat_totals = [c.total_amount for c in result.top_categories]
        assert cat_totals == sorted(cat_totals, reverse=True)
        assert sum(c.percentage_of_total for c in result.top_categories) == pytest.approx(100.0)

        merchant_totals = [m.total_amount for m in result.top_merchants]
        assert merchant_totals == sorted(merchant_totals, reverse=True)
        assert result.top_merchants[0].merchant == "BigBasket"
        assert result.top_merchants[0].total_amount == Decimal("2300.00")
        assert any(m.merchant == "Amazon" for m in result.top_merchants)

    def test_fact_manifest_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """FactManifest is usable and its total_expenses matches MonthlyMetrics sum."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert result.manifest is not None
        assert result.manifest.is_usable is True
        expected_expenses = sum((m.total_expenses for m in result.monthly_metrics), Decimal("0.00"))
        assert result.manifest.total_expenses == expected_expenses

    def test_insights_stage(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """Template insights include INFO observations and zero CRITICAL alerts on healthy cashflow."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        assert len(result.insights) > 0
        assert any(ins.severity == InsightSeverity.INFO for ins in result.insights)
        assert all(ins.severity != InsightSeverity.CRITICAL for ins in result.insights)

    def test_full_pipeline_consistency(
        self,
        run_pipeline: Callable[[Path], PipelineResult],
        synthetic_samples_dir: Path,
    ) -> None:
        """Cross-stage conservation and JSON-serializability invariants hold end-to-end."""
        result = run_pipeline(synthetic_samples_dir / "csv" / "simple_valid.csv")

        excluded_transfers = sum(1 for m in result.transfer_matches if m.should_exclude)
        offset_refunds = sum(1 for m in result.refund_matches if m.is_offset)
        assert len(result.offset_transactions) + excluded_transfers + offset_refunds == len(
            result.parse_result.transactions
        )

        assert result.manifest is not None
        assert result.manifest.total_expenses == sum(
            (m.total_expenses for m in result.monthly_metrics), Decimal("0.00")
        )

        for ins in result.insights:
            serialized = json.dumps(ins.metadata)
            assert isinstance(serialized, str)


def test_internal_transfers_excluded(
    run_pipeline: Callable[[Path], PipelineResult],
    synthetic_samples_dir: Path,
) -> None:
    """Paired internal transfers are tagged INTERNAL_TRANSFER and excluded cleanly."""
    result = run_pipeline(synthetic_samples_dir / "csv" / "internal_transfers.csv")

    assert len(result.transfer_matches) == 2
    assert all(m.transfer_type == TransferType.INTERNAL_TRANSFER for m in result.transfer_matches)
    assert result.clean_transactions == []
    assert result.offset_transactions == []
    assert result.manifest is None
    assert result.insights == []


def test_refunds_offset(
    run_pipeline: Callable[[Path], PipelineResult],
    synthetic_samples_dir: Path,
) -> None:
    """Paired merchant refunds are matched and offset original purchases down to zero."""
    result = run_pipeline(synthetic_samples_dir / "csv" / "refunds.csv")

    assert len(result.refund_matches) == 2
    assert all(m.refund_type == RefundType.REFUND and m.is_offset for m in result.refund_matches)
    assert len(result.offset_transactions) == 2
    assert all(tx.amount == Decimal("0.00") for tx in result.offset_transactions)
    assert result.manifest is not None
    assert result.manifest.is_usable is False
    assert result.insights == []


def test_credit_card_payment_excluded(
    run_pipeline: Callable[[Path], PipelineResult],
    synthetic_samples_dir: Path,
) -> None:
    """Credit card bill payment is excluded while underlying card purchases remain."""
    result = run_pipeline(synthetic_samples_dir / "csv" / "credit_card_payment.csv")

    assert any(
        m.transfer_type == TransferType.CREDIT_CARD_PAYMENT and m.should_exclude
        for m in result.transfer_matches
    )
    assert len(result.clean_transactions) == 2
    assert {tx.merchant for tx in result.offset_transactions} == {"Swiggy", "Amazon"}
    assert result.manifest is not None
    assert result.manifest.total_expenses == Decimal("10000.00")


def test_malformed_rows_partial_success(
    run_pipeline: Callable[[Path], PipelineResult],
    synthetic_samples_dir: Path,
) -> None:
    """Malformed rows yield partial parse success and valid rows complete the pipeline."""
    result = run_pipeline(synthetic_samples_dir / "csv" / "malformed_rows.csv")

    assert result.parse_result.is_partial is True
    assert len(result.parse_result.errors) == 3
    assert len(result.parse_result.transactions) == 2
    assert result.manifest is not None
    assert result.manifest.total_expenses == Decimal("650.00")


def test_empty_file_graceful(
    run_pipeline: Callable[[Path], PipelineResult],
    synthetic_samples_dir: Path,
) -> None:
    """Empty CSV produces zero transactions and skips FactManifest extraction gracefully.

    FactExtractor.extract raises ValueError when monthly metrics are empty, so
    run_pipeline returns manifest=None and insights=[] for zero-transaction inputs.
    """
    result = run_pipeline(synthetic_samples_dir / "csv" / "empty.csv")

    assert result.parse_result.transactions == []
    assert result.categorized == []
    assert result.monthly_metrics == []
    assert result.manifest is None
    assert result.insights == []


@pytest.mark.parametrize("fixture_path,labels", _load_ground_truth_csv_cases())
def test_categorization_matches_ground_truth(
    run_pipeline: Callable[[Path], PipelineResult],
    fixture_path: str,
    labels: list[dict[str, Any]],
) -> None:
    """High-confidence ground-truth categories across all CSV fixtures meet >= 90% accuracy."""
    result = run_pipeline(_SYNTHETIC_DIR / fixture_path)
    high_confidence_labels = [label for label in labels if label["label_confidence"] == "high"]

    correct = sum(
        1
        for label in high_confidence_labels
        if result.categorized[label["transaction_index"]].category.value
        == label["expected_category"]
    )
    accuracy = correct / len(high_confidence_labels)
    assert accuracy >= 0.90, f"{fixture_path}: accuracy {accuracy:.1%} < 90%"


@pytest.mark.slow
def test_pipeline_completes_within_budget(
    run_pipeline: Callable[[Path], PipelineResult],
    synthetic_samples_dir: Path,
) -> None:
    """Smoke-check that the offline 5-row pipeline finishes comfortably under 500ms."""
    csv_path = synthetic_samples_dir / "csv" / "simple_valid.csv"
    start = time.perf_counter()
    result = run_pipeline(csv_path)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert len(result.offset_transactions) == 5
    assert elapsed_ms < 500.0, f"Pipeline took {elapsed_ms:.1f}ms (budget: 500ms)"
