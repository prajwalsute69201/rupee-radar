"""Unit tests for the JSON fact-manifest exporter."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from src.analytics.rankings import CategoryRanking, DistributionStats, MerchantRanking
from src.insights.fact_extractor import FactManifest
from src.insights.narrative_generator import NarrativeResult
from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory
from src.reporting import ExportFormat, JSONExporter


def _make_manifest() -> FactManifest:
    return FactManifest(
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
        months_covered=1,
        total_income=Decimal("85000.00"),
        total_expenses=Decimal("50000.00"),
        net_cashflow=Decimal("35000.00"),
        avg_monthly_expenses=Decimal("50000.00"),
        avg_monthly_income=Decimal("85000.00"),
        top_categories=[
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=Decimal("18000.00"),
                transaction_count=10,
                percentage_of_total=36.0,
                rank=1,
                merchant_count=2,
            )
        ],
        category_percentages_sum_to_100=False,
        top_merchants=[
            MerchantRanking(
                merchant="Swiggy",
                category=TransactionCategory.DINING,
                total_amount=Decimal("12000.00"),
                transaction_count=8,
                percentage_of_total=24.0,
                rank=1,
            )
        ],
        unknown_merchant_percentage=0.0,
        mom_movers=[],
        distribution=DistributionStats(
            count=10,
            mean=Decimal("5000.00"),
            median=Decimal("4500.00"),
            std=Decimal("2500.00"),
            p50=Decimal("4500.00"),
            p90=Decimal("9000.00"),
            p95=Decimal("10500.00"),
            p99=Decimal("12000.00"),
            min=Decimal("500.00"),
            max=Decimal("12000.00"),
            total=Decimal("50000.00"),
        ),
        merchant_hhi=2500.0,
        hhi_interpretation="moderate",
        recurring_count=1,
        recurring_annualized_total=Decimal("120000.00"),
        recurring_share_of_expenses=20.0,
        has_unknown_merchants=False,
        has_partial_months=False,
        excluded_categories=[],
    )


def _make_insight() -> Insight:
    return Insight(
        id="ins-1",
        severity=InsightSeverity.INFO,
        title="Top spending category",
        message="Dining totaled ₹18,000.",
        category=TransactionCategory.DINING,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
        metadata={"amount": 18000},
    )


class TestJSONExporter:
    """JSON serialization, Decimal string encoding, UTF-8 ₹, and privacy tests."""

    def test_valid_export_structure_and_decimal_as_string(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        manifest = _make_manifest()
        insight = _make_insight()
        narrative = NarrativeResult(
            narrative="You spent ₹18,000 on dining.",
            source_insight_ids=["ins-1"],
            is_synthesized=True,
        )

        result = JSONExporter().export(manifest, insights=[insight], narrative=narrative)

        assert result.is_success is True
        assert result.format == ExportFormat.JSON
        assert result.filename.startswith("finance_report_")
        assert result.filename.endswith(".json")

        parsed = json.loads(result.content)
        assert set(parsed.keys()) >= {
            "schema_version",
            "generated_at",
            "manifest",
            "insights",
            "narrative",
            "disclaimers",
        }
        assert isinstance(parsed["manifest"]["total_expenses"], str)
        assert parsed["manifest"]["total_expenses"] == "50000.00"
        assert len(parsed["disclaimers"]) > 0

    def test_ensure_ascii_false_preserves_rupee_symbol(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        result = JSONExporter().export(_make_manifest(), insights=[_make_insight()])

        assert "₹" in result.content
        assert "\\u20b9" not in result.content

    def test_unusable_narrative_serialized_as_null(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        unusable = NarrativeResult(
            narrative=None,
            source_insight_ids=[],
            is_synthesized=False,
            discarded_reason="insufficient_anchors",
        )
        result = JSONExporter().export(_make_manifest(), narrative=unusable)

        parsed = json.loads(result.content)
        assert parsed["narrative"] is None

    def test_privacy_mode_blocks_export(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: True)
        result = JSONExporter().export(_make_manifest())

        assert result.is_success is False
        assert result.is_empty is True
        assert "privacy mode" in (result.error_message or "").lower()
