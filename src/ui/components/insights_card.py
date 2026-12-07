"""Grounded insights and verified AI narrative display component for Streamlit.

Renders deterministic template insights (Task 6.2) alongside verified LLM
narrative synthesis (Tasks 6.3 + 6.4) with explicit provenance badges
(``Computed`` vs. ``AI-narrated``), severity-aware left-border styling,
numeric verification status, and mandatory ``AI_USAGE`` disclosures (Task 7.3).

Security & Trust Guarantees
---------------------------
- **Read-only consumer:** Never invokes ``NarrativeGenerator`` or
  ``NumericVerifier`` inside Streamlit reruns; consumes their pre-computed
  results only.
- **Verification-gated narrative display:** If ``verification_result`` is
  ``None`` or ``is_valid`` is ``False``, the AI narrative is withheld and only
  computed template insights are shown.
- **No internal reason leakage:** ``narrative_result.discarded_reason`` (such
  as ``"hallucinated_number"`` or ``"api_error"``) is logged only at ``DEBUG``
  level and mapped to user-friendly status copy.
- **XSS safety:** Template insights use ``unsafe_allow_html=True`` solely for
  the wrapping ``<div>`` card container and HTML-escape ``title``/``message``
  (upstream Task 6.2 templates already avoid raw user text, and any future
  rule incorporating user-supplied merchant names remains escaped). The LLM
  narrative is passed to ``st.markdown()`` *without* ``unsafe_allow_html=True``
  so raw HTML in model output is never executed.
- **CSS companion classes:** Relies on ``.insight-card``, ``.insight-critical``,
  ``.insight-warning``, ``.insight-info``, ``.insight-badge``,
  ``.insight-badge-computed``, and ``.insight-badge-ai`` defined in
  ``src/ui/styles.css``.

Integration Contract (``src/ui/app.py``)
----------------------------------------
Downstream wiring passes pre-computed insights and verification results::

    if "template_insights" in st.session_state:
        card = InsightsCard()
        narrative = st.session_state.get("narrative_result")
        verification = st.session_state.get("verification_result")
        if narrative is not None and verification is not None:
            card.render(
                template_insights=st.session_state["template_insights"],
                narrative_result=narrative,
                verification_result=verification,
                disclaimers=DisclaimerRegistry(),
            )
        else:
            card.render(
                template_insights=st.session_state["template_insights"],
                narrative_result=None,
                verification_result=None,
            )
"""

from __future__ import annotations

import html
import logging
from enum import StrEnum

import streamlit as st
from pydantic import BaseModel, ConfigDict

from src.insights.narrative_generator import NarrativeResult
from src.insights.numeric_verifier import VerificationResult
from src.legal.disclaimers import DisclaimerRegistry, DisclaimerType
from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory

logger = logging.getLogger(__name__)

_SEVERITY_ORDER: dict[InsightSeverity, int] = {
    InsightSeverity.CRITICAL: 0,
    InsightSeverity.WARNING: 1,
    InsightSeverity.INFO: 2,
}

_SEVERITY_CSS_CLASS: dict[InsightSeverity, str] = {
    InsightSeverity.CRITICAL: "insight-critical",
    InsightSeverity.WARNING: "insight-warning",
    InsightSeverity.INFO: "insight-info",
}


class InsightSource(StrEnum):
    """Provenance label distinguishing deterministic facts from AI prose."""

    TEMPLATE = "template"
    LLM_NARRATIVE = "llm_narrative"


class RenderedInsight(BaseModel):
    """UI-specific normalized insight view-model decoupled from domain storage."""

    model_config = ConfigDict(frozen=True)

    source: InsightSource
    severity: InsightSeverity
    title: str
    message: str
    category: TransactionCategory | None = None
    insight_id: str
    css_class: str


class InsightsCardConfig(BaseModel):
    """Configuration options controlling insights and AI narrative display.

    Attributes:
        show_template_insights: Render deterministic template insights (primary facts).
        show_llm_narrative: Render the verified AI narrative section when available.
        llm_narrative_expanded: Keep the narrative expander collapsed by default
            so facts appear above prose.
        show_source_badges: Display ``Computed`` / ``AI-narrated`` provenance badges.
        show_verification_status: Display numeric verification summary caption.
        max_template_insights: Maximum template cards shown (prioritized by severity).
    """

    model_config = ConfigDict(frozen=True)

    show_template_insights: bool = True
    show_llm_narrative: bool = True
    llm_narrative_expanded: bool = False
    show_source_badges: bool = True
    show_verification_status: bool = True
    max_template_insights: int = 10


class InsightsCard:
    """Pure insight transformer and Streamlit renderer for grounded insights."""

    def __init__(self, config: InsightsCardConfig | None = None) -> None:
        """Initialize the insights card component with optional :class:`InsightsCardConfig`."""
        self._config = config if config is not None else InsightsCardConfig()

    @property
    def config(self) -> InsightsCardConfig:
        """Return the active :class:`InsightsCardConfig`."""
        return self._config

    def build_rendered_insights(self, insights: list[Insight]) -> list[RenderedInsight]:
        """Sort, truncate, and convert canonical :class:`Insight` objects to UI models.

        Pure and side-effect-free for unit testing without Streamlit.
        """
        sorted_insights = sorted(
            insights,
            key=lambda ins: (_SEVERITY_ORDER[ins.severity], ins.id),
        )
        capped = sorted_insights[: self._config.max_template_insights]
        return [
            RenderedInsight(
                source=InsightSource.TEMPLATE,
                severity=ins.severity,
                title=ins.title,
                message=ins.message,
                category=ins.category,
                insight_id=ins.id,
                css_class=_SEVERITY_CSS_CLASS[ins.severity],
            )
            for ins in capped
        ]

    def render(
        self,
        *,
        template_insights: list[Insight],
        narrative_result: NarrativeResult | None,
        verification_result: VerificationResult | None,
        disclaimers: DisclaimerRegistry | None = None,
        key: str = "insights-card",
    ) -> None:
        """Render computed template insights and verification-gated LLM narrative.

        Args:
            template_insights: Deterministic insights produced by Task 6.2.
            narrative_result: Optional synthesis output from Task 6.3.
            verification_result: Numeric guardrail verification from Task 6.4.
                If ``None`` or ``is_valid=False``, the AI narrative is withheld.
            disclaimers: Optional :class:`DisclaimerRegistry` used to display the
                mandatory ``AI_USAGE`` disclosure below verified narratives.
            key: Base widget/container key prefix for CSS scoping.
        """
        has_templates = self._config.show_template_insights and bool(template_insights)
        has_narrative = self._config.show_llm_narrative and narrative_result is not None

        if not has_templates and not has_narrative:
            st.info("No insights available for this period.")
            return

        # Step 1: Section header and period caption
        st.subheader("Insights")
        if template_insights:
            period_start = min(ins.period_start for ins in template_insights)
            period_end = max(ins.period_end for ins in template_insights)
            st.caption(f"Period: {period_start:%d %b %Y} to {period_end:%d %b %Y}")

        # Step 2: Deterministic template insights ("Computed")
        if has_templates:
            rendered = self.build_rendered_insights(template_insights)
            badge_html = (
                '<span class="insight-badge insight-badge-computed">Computed</span>'
                if self._config.show_source_badges
                else ""
            )
            for item in rendered:
                with st.container(key=f"{key}-{item.insight_id}"):
                    safe_title = html.escape(item.title)
                    safe_message = html.escape(item.message)
                    st.markdown(
                        f'<div class="insight-card {item.css_class}">'
                        f"{badge_html}"
                        f'<div class="insight-title">{safe_title}</div>'
                        f'<div class="insight-message">{safe_message}</div>'
                        f"</div>",
                        unsafe_allow_html=True,
                    )

        # Step 3: Verification-gated LLM narrative ("AI-narrated")
        if has_narrative and narrative_result is not None:
            self._render_narrative_section(
                narrative_result=narrative_result,
                verification_result=verification_result,
                disclaimers=disclaimers,
            )

    def _render_narrative_section(
        self,
        *,
        narrative_result: NarrativeResult,
        verification_result: VerificationResult | None,
        disclaimers: DisclaimerRegistry | None,
    ) -> None:
        """Apply strict verification guards before rendering any AI-narrated prose."""
        if verification_result is not None and not verification_result.is_valid:
            logger.debug(
                "Withholding LLM narrative due to numeric verification failure: %s",
                verification_result.failure_reason,
            )
            st.warning(
                "Narrative withheld \u2014 verification failed. Showing computed insights only."
            )
            return

        if not narrative_result.is_usable:
            logger.debug(
                "LLM narrative unavailable (discarded_reason=%s)",
                narrative_result.discarded_reason,
            )
            if narrative_result.discarded_reason == "insufficient_anchors":
                st.caption("Not enough facts to synthesize a narrative.")
            else:
                st.caption("Narrative unavailable.")
            return

        # Conservative contract: never display an unverified narrative.
        if verification_result is None:
            st.caption("Narrative withheld \u2014 verification not performed.")
            return

        with st.expander("Narrative summary", expanded=self._config.llm_narrative_expanded):
            if self._config.show_source_badges:
                st.markdown(
                    '<span class="insight-badge insight-badge-ai">AI-narrated</span>',
                    unsafe_allow_html=True,
                )

            if narrative_result.narrative is not None:
                # Never pass unsafe_allow_html=True for LLM-generated prose.
                st.markdown(narrative_result.narrative)

            if self._config.show_verification_status:
                st.caption(f"✓ Verified against {verification_result.total_claims} numeric claims.")

            if disclaimers is not None:
                st.caption(disclaimers.get(DisclaimerType.AI_USAGE).short_form)
