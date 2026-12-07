"""Unit tests for the self-contained HTML report exporter."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from src.analytics.projections import AnnualProjection
from src.analytics.rankings import CategoryRanking, DistributionStats, MerchantRanking
from src.analytics.variance_classifier import VarianceType
from src.insights.fact_extractor import FactManifest
from src.insights.narrative_generator import NarrativeResult
from src.models.insights import Insight, InsightSeverity
from src.models.metrics import MonthlyMetrics
from src.models.recurring import Frequency
from src.models.transaction import TransactionCategory
from src.reporting import ExportFormat, HTMLExporter


def _make_html_inputs() -> dict[str, object]:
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
            severity=InsightSeverity.WARNING,
            title="High Dining Share",
            message="Dining reached ₹1,80,000.",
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


class TestHTMLExporter:
    """Self-contained HTML structure, XSS escaping, narrative gating, and privacy tests."""

    def test_valid_export_doctype_inline_style_and_tables(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        inputs = _make_html_inputs()
        narrative = NarrativeResult(
            narrative="Your overall spending remained well-balanced.",
            source_insight_ids=["ins-1"],
            is_synthesized=True,
        )

        result = HTMLExporter().export(
            inputs["manifest"],  # type: ignore[arg-type]
            monthly=inputs["monthly"],  # type: ignore[arg-type]
            categories=inputs["categories"],  # type: ignore[arg-type]
            merchants=inputs["merchants"],  # type: ignore[arg-type]
            recurring=inputs["recurring"],  # type: ignore[arg-type]
            insights=inputs["insights"],  # type: ignore[arg-type]
            narrative=narrative,
        )

        assert result.is_success is True
        assert result.format == ExportFormat.HTML
        assert result.filename.endswith(".html")
        assert result.content.startswith("<!DOCTYPE html>")
        assert "<style>" in result.content
        assert "₹6,00,000" in result.content
        assert "<h2>Narrative Summary</h2>" in result.content

    def test_xss_script_tag_in_narrative_is_escaped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        inputs = _make_html_inputs()
        malicious = NarrativeResult(
            narrative="<script>alert(1)</script> Spending summary.",
            source_insight_ids=["ins-1"],
            is_synthesized=True,
        )

        result = HTMLExporter().export(
            inputs["manifest"],  # type: ignore[arg-type]
            monthly=inputs["monthly"],  # type: ignore[arg-type]
            categories=inputs["categories"],  # type: ignore[arg-type]
            merchants=inputs["merchants"],  # type: ignore[arg-type]
            recurring=inputs["recurring"],  # type: ignore[arg-type]
            insights=inputs["insights"],  # type: ignore[arg-type]
            narrative=malicious,
        )

        assert result.is_success is True
        assert "<script>" not in result.content
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in result.content

    def test_unusable_narrative_omitted_with_html_comment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: False)
        inputs = _make_html_inputs()
        unusable = NarrativeResult(
            narrative="Unverified prose",
            source_insight_ids=[],
            is_synthesized=False,
            discarded_reason="hallucinated_number",
        )

        result = HTMLExporter().export(
            inputs["manifest"],  # type: ignore[arg-type]
            monthly=inputs["monthly"],  # type: ignore[arg-type]
            categories=inputs["categories"],  # type: ignore[arg-type]
            merchants=inputs["merchants"],  # type: ignore[arg-type]
            recurring=inputs["recurring"],  # type: ignore[arg-type]
            insights=inputs["insights"],  # type: ignore[arg-type]
            narrative=unusable,
        )

        assert result.is_success is True
        assert "<!-- Narrative withheld: verification failed -->" in result.content
        assert "Unverified prose" not in result.content

    def test_privacy_mode_blocks_export(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("src.ui.components.privacy_toggle.is_privacy_mode", lambda: True)
        inputs = _make_html_inputs()

        result = HTMLExporter().export(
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
