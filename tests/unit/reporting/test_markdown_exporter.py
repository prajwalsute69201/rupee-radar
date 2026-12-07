"""Unit tests for the Markdown report exporter."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from src.analytics.projections import AnnualProjection
from src.analytics.rankings import CategoryRanking, DistributionStats, MerchantRanking
from src.analytics.variance_classifier import VarianceType
from src.insights.fact_extractor import FactManifest
from src.insights.narrative_generator import NarrativeResult
from src.legal import DisclaimerRegistry, DisclaimerType
from src.models.insights import Insight, InsightSeverity
from src.models.metrics import MonthlyMetrics
from src.models.recurring import Frequency
from src.models.transaction import TransactionCategory
from src.reporting import ExportFormat, MarkdownExporter


def _make_report_inputs() -> dict[str, object]:
    manifest = FactManifest(
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
        months_covered=12,
        total_income=Decimal("600000"),
        total_expenses=Decimal("480000"),
        net_cashflow=Decimal("120000"),
        avg_monthly_expenses=Decimal("40000"),
        avg_monthly_income=Decimal("50000"),
        top_categories=[
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=Decimal("180000"),
                transaction_count=50,
                percentage_of_total=37.5,
                rank=1,
                merchant_count=5,
            )
        ],
        category_percentages_sum_to_100=False,
        top_merchants=[
            MerchantRanking(
                merchant="Swiggy",
                category=TransactionCategory.DINING,
                total_amount=Decimal("90000"),
                transaction_count=40,
                percentage_of_total=18.8,
                rank=1,
            )
        ],
        unknown_merchant_percentage=0.0,
        mom_movers=[],
        distribution=DistributionStats(
            count=50,
            mean=Decimal("9600"),
            median=Decimal("5000"),
            std=Decimal("3000"),
            p50=Decimal("5000"),
            p90=Decimal("18000"),
            p95=Decimal("22000"),
            p99=Decimal("30000"),
            min=Decimal("200"),
            max=Decimal("35000"),
            total=Decimal("480000"),
        ),
        merchant_hhi=2000.0,
        hhi_interpretation="moderate",
        recurring_count=1,
        recurring_annualized_total=Decimal("180000"),
        recurring_share_of_expenses=37.5,
        has_unknown_merchants=False,
        has_partial_months=False,
        excluded_categories=[],
    )
    monthly = [
        MonthlyMetrics(
            year=2024,
            month=1,
            total_income=Decimal("50000"),
            total_expenses=Decimal("40000"),
            net_cashflow=Decimal("10000"),
            by_category=[],
            transaction_count=10,
        )
    ]
    recurring = [
        AnnualProjection(
            merchant="Landlord",
            category=TransactionCategory.RENT,
            frequency=Frequency.MONTHLY,
            variance_type=VarianceType.FIXED,
            annualized_amount=Decimal("180000"),
            monthly_equivalent=Decimal("15000"),
            confidence=0.95,
            transaction_ids=["tx-1", "tx-2"],
        )
    ]
    insights = [
        Insight(
            id="ins-1",
            severity=InsightSeverity.INFO,
            title="Top Category",
            message="DINING accounted for ₹1,80,000.",
            category=TransactionCategory.DINING,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 12, 31),
        )
    ]
    return {
        "manifest": manifest,
        "monthly": monthly,
        "categories": manifest.top_categories,
        "merchants": manifest.top_merchants,
        "recurring": recurring,
        "insights": insights,
    }


class TestMarkdownExporter:
    """Markdown report formatting, frontmatter, disclaimers, and privacy tests."""

    def test_valid_export_contains_frontmatter_sections_and_disclaimers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        inputs = _make_report_inputs()
        narrative = NarrativeResult(
            narrative="Dining was your highest spending category in 2024.",
            source_insight_ids=["ins-1"],
            is_synthesized=True,
        )

        result = MarkdownExporter().export(
            inputs["manifest"],  # type: ignore[arg-type]
            monthly=inputs["monthly"],  # type: ignore[arg-type]
            categories=inputs["categories"],  # type: ignore[arg-type]
            merchants=inputs["merchants"],  # type: ignore[arg-type]
            recurring=inputs["recurring"],  # type: ignore[arg-type]
            insights=inputs["insights"],  # type: ignore[arg-type]
            narrative=narrative,
        )

        assert result.is_success is True
        assert result.format == ExportFormat.MARKDOWN
        assert result.filename.endswith(".md")
        assert result.content.startswith("---\n")
        assert "period: 2024-01-01 to 2024-12-31" in result.content
        assert "# Personal Finance Report" in result.content
        assert "## Summary" in result.content
        assert "₹6,00,000" in result.content
        assert "## Top Categories" in result.content
        assert "## Narrative Summary" in result.content
        assert DisclaimerRegistry().get(DisclaimerType.SEBI_REGISTRATION).short_form in (
            result.content
        )

    def test_unusable_narrative_omitted_without_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        inputs = _make_report_inputs()
        unusable = NarrativeResult(
            narrative="Rejected prose",
            source_insight_ids=[],
            is_synthesized=False,
            discarded_reason="hallucinated_number",
        )

        result = MarkdownExporter().export(
            inputs["manifest"],  # type: ignore[arg-type]
            monthly=inputs["monthly"],  # type: ignore[arg-type]
            categories=inputs["categories"],  # type: ignore[arg-type]
            merchants=inputs["merchants"],  # type: ignore[arg-type]
            recurring=inputs["recurring"],  # type: ignore[arg-type]
            insights=inputs["insights"],  # type: ignore[arg-type]
            narrative=unusable,
        )

        assert result.is_success is True
        assert "## Narrative Summary" not in result.content
        assert "Rejected prose" not in result.content

    def test_privacy_mode_blocks_export(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: True)
        inputs = _make_report_inputs()

        result = MarkdownExporter().export(
            inputs["manifest"],  # type: ignore[arg-type]
            monthly=inputs["monthly"],  # type: ignore[arg-type]
            categories=inputs["categories"],  # type: ignore[arg-type]
            merchants=inputs["merchants"],  # type: ignore[arg-type]
            recurring=inputs["recurring"],  # type: ignore[arg-type]
            insights=inputs["insights"],  # type: ignore[arg-type]
        )

        assert result.is_success is False
        assert result.is_empty is True
        assert "privacy mode" in (result.error_message or "").lower()
