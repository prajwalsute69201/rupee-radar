"""Unit tests for Tier 2 grounded LLM narrative synthesizer (NarrativeGenerator)."""

from __future__ import annotations

import json
import os
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from src.analytics.rankings import (
    CategoryRanking,
    DistributionStats,
    MerchantRanking,
    MoMMover,
)
from src.insights.fact_extractor import FactManifest
from src.insights.narrative_generator import (
    NarrativeConfig,
    NarrativeGenerator,
    NarrativeResponse,
    NarrativeResult,
)
from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory

# ---------------------------------------------------------------------------
# Fixtures & Helpers
# ---------------------------------------------------------------------------


def _create_test_manifest(
    *,
    total_income: Decimal = Decimal("50000.00"),
    total_expenses: Decimal = Decimal("30000.00"),
    net_cashflow: Decimal = Decimal("20000.00"),
    months_covered: int = 1,
) -> FactManifest:
    """Helper to construct valid FactManifest instances for synthesizer testing."""
    top_categories = [
        CategoryRanking(
            category=TransactionCategory.DINING,
            total_amount=Decimal("18000.00"),
            transaction_count=12,
            percentage_of_total=36.0,
            rank=1,
            merchant_count=3,
        )
    ]
    top_merchants = [
        MerchantRanking(
            merchant="Swiggy",
            category=TransactionCategory.DINING,
            total_amount=Decimal("8400.00"),
            transaction_count=12,
            percentage_of_total=28.0,
            rank=1,
        )
    ]
    distribution = DistributionStats(
        count=15,
        mean=Decimal("2000.00"),
        median=Decimal("1500.00"),
        std=Decimal("800.00"),
        p50=Decimal("1500.00"),
        p90=Decimal("3500.00"),
        p95=Decimal("4000.00"),
        p99=Decimal("4500.00"),
        min=Decimal("200.00"),
        max=Decimal("4500.00"),
        total=total_expenses,
    )
    mom_movers = [
        MoMMover(
            category=TransactionCategory.DINING,
            current_year=2024,
            current_month=2,
            current_month_total=Decimal("3500.00"),
            previous_month_total=Decimal("2500.00"),
            absolute_change=Decimal("1000.00"),
            percentage_change=40.0,
            direction="up",
        )
    ]

    return FactManifest(
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
        months_covered=months_covered,
        total_income=total_income,
        total_expenses=total_expenses,
        net_cashflow=net_cashflow,
        avg_monthly_expenses=total_expenses / Decimal(months_covered)
        if months_covered > 0
        else Decimal("0"),
        avg_monthly_income=total_income / Decimal(months_covered)
        if months_covered > 0
        else Decimal("0"),
        top_categories=top_categories,
        category_percentages_sum_to_100=True,
        top_merchants=top_merchants,
        unknown_merchant_percentage=5.0,
        mom_movers=mom_movers,
        distribution=distribution,
        merchant_hhi=1200.0,
        hhi_interpretation="competitive",
        recurring_count=2,
        recurring_annualized_total=Decimal("7788.00"),
        recurring_share_of_expenses=20.0,
        has_unknown_merchants=False,
        has_partial_months=False,
        excluded_categories=[],
    )


def _create_test_template_insights() -> list[Insight]:
    """Helper to create sample template-generated insights for anchoring."""
    return [
        Insight(
            id="anchor-cat-1",
            severity=InsightSeverity.INFO,
            title="Dining is your largest expense",
            message="You spent ₹18,000 on Dining, accounting for 36.0% of your total expenses across 12 transactions.",
            category=TransactionCategory.DINING,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 1, 31),
            metadata={"amount": 18000.0, "share_of_total": 36.0},
        ),
        Insight(
            id="anchor-merch-1",
            severity=InsightSeverity.INFO,
            title="High spending at Swiggy",
            message="You spent ₹8,400 at Swiggy, representing 28.0% of your monthly expenses across 12 transactions.",
            category=None,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 1, 31),
            metadata={"amount": 8400.0, "share_of_total": 28.0},
        ),
        Insight(
            id="anchor-mom-1",
            severity=InsightSeverity.WARNING,
            title="Spending surge in Dining",
            message="Spending on Dining increased by ₹1,000 (+40.0%) compared to last month, reaching ₹3,500.",
            category=TransactionCategory.DINING,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 1, 31),
            metadata={"absolute_change": 1000.0, "percentage_change": 40.0},
        ),
    ]


# ---------------------------------------------------------------------------
# Mocked Unit Tests
# ---------------------------------------------------------------------------


def test_missing_api_key_raises_value_error() -> None:
    """Verify that missing API key raises ValueError referencing environment config."""
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(ValueError, match="GEMINI_API_KEY must be provided"):
            NarrativeGenerator(api_key=None)


def test_manifest_not_usable_skips_api_call() -> None:
    """Verify that an unusable manifest returns immediately without invoking Gemini."""
    manifest = _create_test_manifest(total_expenses=Decimal("0.00"))
    assert not manifest.is_usable

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, _create_test_template_insights())

        assert isinstance(result, NarrativeResult)
        assert result.narrative is None
        assert result.is_synthesized is False
        assert result.is_usable is False
        assert result.discarded_reason == "manifest_not_usable"
        assert result.source_insight_ids == []
        mock_client.models.generate_content.assert_not_called()


def test_insufficient_anchors_skips_api_call() -> None:
    """Verify that fewer than min_template_insights anchors aborts without API call."""
    manifest = _create_test_manifest()
    single_anchor = [_create_test_template_insights()[0]]

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, single_anchor)

        assert result.narrative is None
        assert result.is_synthesized is False
        assert result.discarded_reason == "insufficient_anchors"
        assert result.source_insight_ids == ["anchor-cat-1"]
        mock_client.models.generate_content.assert_not_called()


def test_valid_gemini_json_response() -> None:
    """Verify that valid structured JSON from Gemini parses into a populated NarrativeResult."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    mock_llm_text = (
        "Your food delivery habit is the primary driver of expenses this month. "
        "Swiggy alone accounted for ₹8,400 across 12 orders, pushing total Dining to ₹18,000 "
        "(36.0% of your total spend). With Dining surging +40.0% over last month, "
        "curbing takeout orders will immediately restore your savings rate."
    )
    mock_response_json = NarrativeResponse(
        narrative=mock_llm_text,
        cited_insight_ids=["anchor-cat-1", "anchor-merch-1", "anchor-mom-1"],
    ).model_dump_json()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = mock_response_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is True
        assert result.is_usable is True
        assert result.narrative == mock_llm_text
        assert result.source_insight_ids == [
            "anchor-cat-1",
            "anchor-merch-1",
            "anchor-mom-1",
        ]
        assert result.discarded_reason is None
        assert result.tier == 2


def test_hallucinated_number_discarded() -> None:
    """Verify that fabricated numbers not in the manifest or anchors trigger hallucinated_number rejection."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    # ₹99,999 is fabricated and nowhere in manifest or anchors
    mock_llm_text = "You spent ₹99,999 on shopping this month, accounting for 50% of your expenses."
    mock_response_json = NarrativeResponse(
        narrative=mock_llm_text,
        cited_insight_ids=["anchor-cat-1"],
    ).model_dump_json()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = mock_response_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is False
        assert result.narrative is None
        assert result.discarded_reason == "hallucinated_number"
        assert result.source_insight_ids == ["anchor-cat-1"]


def test_invalid_json_response_discarded() -> None:
    """Verify that unparseable non-JSON text from Gemini returns invalid_response without retrying."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "Error 500: Internal Server Error (not json)"
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is False
        assert result.narrative is None
        assert result.discarded_reason == "invalid_response"


def test_schema_mismatch_discarded() -> None:
    """Verify that JSON missing mandatory NarrativeResponse fields triggers invalid_response."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    # Missing cited_insight_ids and narrative is empty string
    invalid_schema_json = json.dumps({"wrong_field": "data"})

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = invalid_schema_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is False
        assert result.narrative is None
        assert result.discarded_reason == "invalid_response"


def test_api_timeout_retries_and_discards() -> None:
    """Verify that network/timeout exceptions retry max_retries times and return api_error."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = TimeoutError("Deadline exceeded")
        mock_client_cls.return_value = mock_client

        config = NarrativeConfig(max_retries=2)
        generator = NarrativeGenerator(api_key="test-key", config=config)
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is False
        assert result.narrative is None
        assert result.discarded_reason == "api_error"
        # 1 initial attempt + 2 retries = 3 calls
        assert mock_client.models.generate_content.call_count == 3


def test_rate_limit_429_retried_once_then_fails() -> None:
    """Verify that 429 rate limit errors are only retried once to avoid burning quota."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = Exception(
            "429 Resource has been exhausted (rate limit exceeded)"
        )
        mock_client_cls.return_value = mock_client

        config = NarrativeConfig(max_retries=5)  # even with 5 max_retries, 429 stops after 1 retry
        generator = NarrativeGenerator(api_key="test-key", config=config)
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is False
        assert result.narrative is None
        assert result.discarded_reason == "api_error"
        # 1 initial + 1 retry = 2 calls
        assert mock_client.models.generate_content.call_count == 2


def test_prompt_construction_contents() -> None:
    """Verify that prompt contains both the serialized manifest JSON and template insight anchors."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = NarrativeResponse(
            narrative="Spending is concentrated on Swiggy.",
            cited_insight_ids=["anchor-cat-1"],
        ).model_dump_json()
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        _ = generator.synthesize(manifest, anchors)

        mock_client.models.generate_content.assert_called_once()
        _, call_kwargs = mock_client.models.generate_content.call_args
        prompt = call_kwargs["contents"]

        # Check prompt contains manifest elements
        assert "VERIFIED FACTS (JSON):" in prompt
        assert '"total_expenses": "30000.00"' in prompt or '"total_expenses": 30000.0' in prompt
        assert '"Swiggy"' in prompt

        # Check prompt contains anchor elements
        assert "TEMPLATE INSIGHTS (use these as anchors):" in prompt
        assert "anchor-cat-1" in prompt
        assert "anchor-merch-1" in prompt
        assert "anchor-mom-1" in prompt
        assert "Dining is your largest expense" in prompt


def test_narrative_with_no_numbers_is_valid() -> None:
    """Verify that qualitative narratives without numbers pass the hallucination guard."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    # Valid synthesis with purely qualitative summary
    qualitative_text = (
        "Your monthly expenses are primarily driven by food delivery and takeout. "
        "A small number of transactions account for the majority of your discretionary budget. "
        "Consolidating food orders could immediately improve your monthly surplus."
    )
    mock_response_json = NarrativeResponse(
        narrative=qualitative_text,
        cited_insight_ids=["anchor-cat-1", "anchor-merch-1"],
    ).model_dump_json()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = mock_response_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        generator = NarrativeGenerator(api_key="test-key")
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is True
        assert result.narrative == qualitative_text
        assert result.discarded_reason is None


def test_narrative_truncation_on_sentence_boundary() -> None:
    """Verify that overly long narratives are cleanly truncated at the last sentence boundary."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    sentence_1 = "You spent ₹18,000 on Dining this month across 12 orders. "  # 55 chars
    sentence_2 = "Swiggy accounted for ₹8,400 of that total expenditure. "  # 54 chars
    # Sentence 3 pushes total length over 120 chars
    sentence_3 = (
        "This surge represents a 40.0% increase that significantly diminishes your net savings."
    )

    full_narrative = sentence_1 + sentence_2 + sentence_3

    mock_response_json = NarrativeResponse(
        narrative=full_narrative,
        cited_insight_ids=["anchor-cat-1"],
    ).model_dump_json()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = mock_response_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        # Set max_narrative_length so sentence 3 is cut off
        cutoff_len = len(sentence_1) + len(sentence_2) + 15
        config = NarrativeConfig(max_narrative_length=cutoff_len)
        generator = NarrativeGenerator(api_key="test-key", config=config)
        result = generator.synthesize(manifest, anchors)

        assert result.is_synthesized is True
        assert result.narrative is not None
        # Must be truncated to sentence 2 boundary
        expected = (sentence_1 + sentence_2).strip()
        assert result.narrative == expected
        assert len(result.narrative) <= cutoff_len
        assert result.narrative.endswith(".")


# ---------------------------------------------------------------------------
# Real API Integration Test (slow, requires GEMINI_API_KEY)
# ---------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.skipif(
    not os.getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY environment variable is not set",
)
def test_real_gemini_api_synthesis() -> None:
    """Live integration test against the real Gemini API verifying synthesis end-to-end."""
    manifest = _create_test_manifest()
    anchors = _create_test_template_insights()

    generator = NarrativeGenerator()
    result = generator.synthesize(manifest, anchors)

    assert result.is_synthesized is True
    assert result.is_usable is True
    assert result.narrative is not None
    assert len(result.narrative) > 0
    assert len(result.narrative) <= generator.config.max_narrative_length
    assert len(result.source_insight_ids) >= 1
    assert result.discarded_reason is None
    assert result.tier == 2
