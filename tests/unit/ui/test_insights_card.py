"""Unit tests for the grounded insights and verified AI narrative component."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from unittest.mock import patch

from src.insights.narrative_generator import NarrativeResult
from src.insights.numeric_verifier import VerificationResult
from src.legal import DisclaimerRegistry, DisclaimerType
from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory
from src.ui.components import (
    InsightsCard,
    InsightsCardConfig,
    InsightSource,
)


def _make_insight(
    *,
    insight_id: str = "ins-1",
    severity: InsightSeverity = InsightSeverity.INFO,
    title: str = "Top spending category",
    message: str = "Dining accounted for 36% of total spend (₹18,000).",
    category: TransactionCategory | None = TransactionCategory.DINING,
) -> Insight:
    return Insight(
        id=insight_id,
        severity=severity,
        title=title,
        message=message,
        category=category,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
        metadata={"amount": 18000},
    )


def _make_narrative(
    *,
    narrative: str | None = "Your dining spend totaled ₹18,000 in January.",
    is_synthesized: bool = True,
    discarded_reason: str | None = None,
) -> NarrativeResult:
    return NarrativeResult(
        narrative=narrative,
        source_insight_ids=["ins-1", "ins-2"],
        is_synthesized=is_synthesized,
        discarded_reason=discarded_reason,
    )


def _make_verification(
    *,
    is_valid: bool = True,
    total_claims: int = 2,
    failure_reason: str | None = None,
) -> VerificationResult:
    return VerificationResult(
        is_valid=is_valid,
        total_claims=total_claims,
        grounded_claims=total_claims if is_valid else 0,
        ungrounded_claims=0 if is_valid else total_claims,
        ungrounded_details=[],
        score=1.0 if is_valid else 0.0,
        failure_reason=failure_reason,
    )


class TestInsightsCard:
    """Sorting, truncation, trust badges, verification gates, and rendering tests."""

    def test_build_rendered_insights_sorts_by_severity_and_maps_css(self) -> None:
        insights = [
            _make_insight(insight_id="i-info", severity=InsightSeverity.INFO),
            _make_insight(insight_id="i-crit", severity=InsightSeverity.CRITICAL),
            _make_insight(insight_id="i-warn", severity=InsightSeverity.WARNING),
        ]

        rendered = InsightsCard().build_rendered_insights(insights)

        assert [r.severity for r in rendered] == [
            InsightSeverity.CRITICAL,
            InsightSeverity.WARNING,
            InsightSeverity.INFO,
        ]
        assert [r.css_class for r in rendered] == [
            "insight-critical",
            "insight-warning",
            "insight-info",
        ]
        assert all(r.source == InsightSource.TEMPLATE for r in rendered)

    def test_build_rendered_insights_truncates_to_max(self) -> None:
        insights = [_make_insight(insight_id=f"ins-{idx:02d}") for idx in range(15)]
        config = InsightsCardConfig(max_template_insights=10)
        rendered = InsightsCard(config=config).build_rendered_insights(insights)

        assert len(rendered) == 10

    def test_template_rendering_contains_card_class_computed_badge_and_message(self) -> None:
        insight = _make_insight(
            insight_id="ins-1",
            severity=InsightSeverity.INFO,
            title="Steady spending",
            message="Expenses matched monthly average of ₹50,000.",
        )
        markdown_calls: list[tuple[str, bool]] = []

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch("src.ui.components.insights_card.st.caption"),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.insights_card.st.markdown",
                side_effect=lambda text, **kwargs: markdown_calls.append(
                    (str(text), bool(kwargs.get("unsafe_allow_html", False)))
                ),
            ),
        ):
            InsightsCard().render(
                template_insights=[insight],
                narrative_result=None,
                verification_result=None,
            )

        assert len(markdown_calls) == 1
        html_out, is_unsafe = markdown_calls[0]
        assert is_unsafe is True
        assert "insight-card insight-info" in html_out
        assert "insight-badge-computed" in html_out
        assert "Computed" in html_out
        assert "Expenses matched monthly average of ₹50,000." in html_out

    def test_narrative_hidden_on_verification_failure(self) -> None:
        insight = _make_insight()
        narrative = _make_narrative(narrative="Secret wrong ₹99,999 claim")
        verification = _make_verification(is_valid=False, failure_reason="ungrounded_numbers")
        markdown_texts: list[str] = []

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch("src.ui.components.insights_card.st.caption"),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.insights_card.st.markdown",
                side_effect=lambda text, **_kwargs: markdown_texts.append(str(text)),
            ),
            patch("src.ui.components.insights_card.st.warning") as mock_warning,
            patch("src.ui.components.insights_card.st.expander") as mock_expander,
        ):
            InsightsCard().render(
                template_insights=[insight],
                narrative_result=narrative,
                verification_result=verification,
            )

        mock_warning.assert_called_once()
        assert "verification failed" in str(mock_warning.call_args.args[0]).lower()
        mock_expander.assert_not_called()
        assert all("Secret wrong ₹99,999 claim" not in t for t in markdown_texts)

    def test_narrative_hidden_when_verification_is_none(self) -> None:
        insight = _make_insight()
        narrative = _make_narrative(narrative="Unverified narrative prose")
        caption_calls: list[str] = []
        markdown_texts: list[str] = []

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch(
                "src.ui.components.insights_card.st.caption",
                side_effect=lambda text, **_kwargs: caption_calls.append(str(text)),
            ),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.insights_card.st.markdown",
                side_effect=lambda text, **_kwargs: markdown_texts.append(str(text)),
            ),
            patch("src.ui.components.insights_card.st.expander") as mock_expander,
        ):
            InsightsCard().render(
                template_insights=[insight],
                narrative_result=narrative,
                verification_result=None,
            )

        mock_expander.assert_not_called()
        assert any(
            "Narrative withheld \u2014 verification not performed." in c for c in caption_calls
        )
        assert all("Unverified narrative prose" not in t for t in markdown_texts)

    def test_verified_narrative_renders_expander_ai_badge_and_disclaimer(self) -> None:
        insight = _make_insight()
        narrative = _make_narrative(narrative="Your dining spend totaled ₹18,000 in January.")
        verification = _make_verification(is_valid=True, total_claims=2)
        registry = DisclaimerRegistry()
        markdown_calls: list[tuple[str, bool]] = []
        caption_calls: list[str] = []

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch(
                "src.ui.components.insights_card.st.caption",
                side_effect=lambda text, **_kwargs: caption_calls.append(str(text)),
            ),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.insights_card.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ) as mock_expander,
            patch(
                "src.ui.components.insights_card.st.markdown",
                side_effect=lambda text, **kwargs: markdown_calls.append(
                    (str(text), bool(kwargs.get("unsafe_allow_html", False)))
                ),
            ),
        ):
            InsightsCard().render(
                template_insights=[insight],
                narrative_result=narrative,
                verification_result=verification,
                disclaimers=registry,
            )

        mock_expander.assert_called_once_with("Narrative summary", expanded=False)
        # AI badge rendered via HTML, narrative prose rendered WITHOUT unsafe_allow_html
        assert any("AI-narrated" in text and unsafe for text, unsafe in markdown_calls)
        assert any(
            text == "Your dining spend totaled ₹18,000 in January." and not unsafe
            for text, unsafe in markdown_calls
        )
        assert any("Verified against 2 numeric claims" in c for c in caption_calls)
        assert registry.get(DisclaimerType.AI_USAGE).short_form in caption_calls

    def test_empty_inputs_show_no_insights_info(self) -> None:
        with (
            patch("src.ui.components.insights_card.st.info") as mock_info,
            patch("src.ui.components.insights_card.st.subheader") as mock_sub,
        ):
            InsightsCard().render(
                template_insights=[],
                narrative_result=None,
                verification_result=None,
            )

        mock_info.assert_called_once()
        assert "No insights available" in str(mock_info.call_args.args[0])
        mock_sub.assert_not_called()

    def test_template_without_narrative_skips_expander(self) -> None:
        insight = _make_insight()
        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch("src.ui.components.insights_card.st.caption"),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.insights_card.st.markdown"),
            patch("src.ui.components.insights_card.st.expander") as mock_expander,
        ):
            InsightsCard().render(
                template_insights=[insight],
                narrative_result=None,
                verification_result=None,
            )

        mock_expander.assert_not_called()

    def test_show_template_insights_false_skips_templates(self) -> None:
        insight = _make_insight()
        narrative = _make_narrative(narrative="Verified prose")
        verification = _make_verification(is_valid=True)
        config = InsightsCardConfig(show_template_insights=False)
        markdown_texts: list[str] = []

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch("src.ui.components.insights_card.st.caption"),
            patch(
                "src.ui.components.insights_card.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.insights_card.st.markdown",
                side_effect=lambda text, **_kwargs: markdown_texts.append(str(text)),
            ),
        ):
            InsightsCard(config=config).render(
                template_insights=[insight],
                narrative_result=narrative,
                verification_result=verification,
            )

        assert all("insight-badge-computed" not in t for t in markdown_texts)
        assert "Verified prose" in markdown_texts

    def test_show_llm_narrative_false_skips_expander(self) -> None:
        insight = _make_insight()
        narrative = _make_narrative()
        verification = _make_verification(is_valid=True)
        config = InsightsCardConfig(show_llm_narrative=False)

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch("src.ui.components.insights_card.st.caption"),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.insights_card.st.markdown"),
            patch("src.ui.components.insights_card.st.expander") as mock_expander,
        ):
            InsightsCard(config=config).render(
                template_insights=[insight],
                narrative_result=narrative,
                verification_result=verification,
            )

        mock_expander.assert_not_called()

    def test_discarded_reason_never_leaked_to_ui(self) -> None:
        insight = _make_insight()
        narrative = _make_narrative(
            narrative=None,
            is_synthesized=False,
            discarded_reason="hallucinated_number_xyz",
        )
        caption_calls: list[str] = []

        with (
            patch("src.ui.components.insights_card.st.subheader"),
            patch(
                "src.ui.components.insights_card.st.caption",
                side_effect=lambda text, **_kwargs: caption_calls.append(str(text)),
            ),
            patch(
                "src.ui.components.insights_card.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.insights_card.st.markdown"),
        ):
            InsightsCard().render(
                template_insights=[insight],
                narrative_result=narrative,
                verification_result=None,
            )

        assert all("hallucinated_number_xyz" not in c for c in caption_calls)
        assert "Narrative unavailable." in caption_calls
