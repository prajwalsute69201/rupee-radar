"""Tier 2 grounded LLM narrative synthesizer using Google Gemini API.

Consumes FactManifest (from Task 6.1) and deterministic template insights
(from Task 6.2) to synthesize coherent, cross-fact financial observations.
The LLM does not perform arithmetic; it weaves pre-verified numbers into an
actionable narrative. Any output that invents or contradicts numbers is rejected.
"""

from __future__ import annotations

import json
import logging
import os
import re
from decimal import Decimal

from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field

from src.insights.fact_extractor import FactManifest
from src.models.insights import Insight

logger = logging.getLogger(__name__)

# Allow extra fields on GenerateContentConfig if needed
try:
    from google.genai import types as genai_types

    genai_types.GenerateContentConfig.model_config["extra"] = "allow"
    genai_types.GenerateContentConfig.model_rebuild(force=True)
except Exception:
    pass


# ---------------------------------------------------------------------------
# Models & Configuration
# ---------------------------------------------------------------------------


class NarrativeConfig(BaseModel):
    """Configuration options for narrative synthesis via Gemini API."""

    model_config = ConfigDict(frozen=True)

    model: str = "gemini-2.5-flash"
    temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    max_output_tokens: int = 1024
    max_retries: int = 2
    timeout_seconds: float = 30.0
    min_template_insights: int = 2  # don't call LLM if fewer anchors
    max_narrative_length: int = 800  # chars, truncate if LLM rambles


class NarrativeResponse(BaseModel):
    """Pydantic schema used by Gemini to generate structured JSON response."""

    narrative: str = Field(min_length=1, max_length=2000)
    cited_insight_ids: list[str] = Field(min_length=1)


class NarrativeResult(BaseModel):
    """Result of narrative synthesis over verified fact manifest and template anchors."""

    model_config = ConfigDict(frozen=True)

    narrative: str | None = None  # None if synthesis skipped or failed
    source_insight_ids: list[str] = Field(
        default_factory=list
    )  # template insight IDs used as anchors
    is_synthesized: bool  # False if skipped/failed
    discarded_reason: str | None = None  # why synthesis was skipped/failed
    tier: int = 2  # tier 2 = LLM synthesis (template is tier 1)

    @property
    def is_usable(self) -> bool:
        """Return True if synthesis succeeded and produced a usable narrative."""
        return self.narrative is not None and self.is_synthesized


# ---------------------------------------------------------------------------
# Helpers for Hallucination Guard & Truncation
# ---------------------------------------------------------------------------


def _extract_numbers_from_text(text: str) -> list[float]:
    """Extract all numbers from text (handling commas, decimals)."""
    raw_matches = re.findall(r"\b[\d,]+(?:\.\d+)?\b", text)
    nums: list[float] = []
    for m in raw_matches:
        cleaned = m.replace(",", "")
        try:
            nums.append(float(cleaned))
        except ValueError:
            continue
    return nums


def _build_number_whitelist(manifest: FactManifest, template_insights: list[Insight]) -> set[float]:
    """Extract all numbers present in the manifest and template insights."""
    whitelist: set[float] = set()

    # 1. Extract from manifest JSON
    manifest_json = json.dumps(manifest.model_dump(mode="json"))
    for num in _extract_numbers_from_text(manifest_json):
        whitelist.add(num)
        if num.is_integer():
            whitelist.add(float(int(num)))

    # 2. Extract from template insights (title, message, and metadata)
    for ins in template_insights:
        for num in _extract_numbers_from_text(ins.title):
            whitelist.add(num)
        for num in _extract_numbers_from_text(ins.message):
            whitelist.add(num)
        for val in ins.metadata.values():
            if isinstance(val, (int, float, Decimal)):
                whitelist.add(float(val))
            elif isinstance(val, str):
                for num in _extract_numbers_from_text(val):
                    whitelist.add(num)

    # 3. Add rounded variants for all floats (e.g., 36.52 -> 36.5, 37.0)
    rounded: set[float] = set()
    for n in whitelist:
        rounded.add(round(n, 1))
        rounded.add(round(n, 2))
    whitelist.update(rounded)

    return whitelist


def _is_number_allowed(candidate: float, whitelist: set[float], tolerance: float = 1e-4) -> bool:
    """Check if candidate number exists in whitelist within numerical tolerance."""
    if candidate in whitelist:
        return True
    return any(abs(candidate - w) <= tolerance for w in whitelist)


def _check_narrative_hallucinations(
    narrative: str, manifest: FactManifest, template_insights: list[Insight]
) -> bool:
    """Return True if all numbers in narrative are present in manifest/insights.

    Extracts numbers using currency patterns (₹...) and percentage patterns (...%).
    """
    whitelist = _build_number_whitelist(manifest, template_insights)

    # Extract currency numbers: ₹18,000, Rs. 18,000, INR 18,000
    currency_matches = re.findall(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)", narrative)
    # Extract percentage numbers: 36.0%, 40%
    percentage_matches = re.findall(r"([\d,]+(?:\.\d+)?)\s*(?:%|percent)", narrative)

    all_matched_tokens = currency_matches + percentage_matches

    for token in all_matched_tokens:
        cleaned = token.replace(",", "")
        try:
            val = float(cleaned)
        except ValueError:
            return False

        if not _is_number_allowed(val, whitelist):
            return False

    return True


def _truncate_narrative(text: str, max_length: int) -> str:
    """Truncate text at the last sentence boundary before max_length if exceeded."""
    if len(text) <= max_length:
        return text

    truncated_slice = text[:max_length]
    last_boundary = -1
    for punct in (".", "!", "?"):
        idx = truncated_slice.rfind(punct)
        if idx > last_boundary:
            last_boundary = idx

    if last_boundary != -1:
        return truncated_slice[: last_boundary + 1].strip()

    return truncated_slice.strip()


# ---------------------------------------------------------------------------
# Narrative Generator Class
# ---------------------------------------------------------------------------


class NarrativeGenerator:
    """Tier 2 grounded LLM narrative synthesizer using Gemini API."""

    def __init__(
        self,
        api_key: str | None = None,
        config: NarrativeConfig | None = None,
    ) -> None:
        """Initialize the narrative synthesizer.

        Args:
            api_key: Gemini API key. Defaults to GEMINI_API_KEY environment variable.
            config: Optional NarrativeConfig. Defaults to default policy.

        Raises:
            ValueError: If api_key is None and GEMINI_API_KEY is not set in environment.
        """
        resolved_key = api_key or os.getenv("GEMINI_API_KEY")
        if not resolved_key:
            raise ValueError(
                "GEMINI_API_KEY must be provided or set in environment (.env). "
                "Refer to .env.example for configuration."
            )

        self.api_key = resolved_key
        self.config = config or NarrativeConfig()
        self._client = genai.Client(api_key=self.api_key)

    def synthesize(
        self, manifest: FactManifest, template_insights: list[Insight]
    ) -> NarrativeResult:
        """Synthesize narrative observation from FactManifest and template insights.

        Step 0: Pre-flight checks on manifest usability and anchor count.
        Step 1: Construct prompt injecting manifest JSON and template insights.
        Step 2: Invoke Gemini API with structured JSON output schema and retries.
        Step 3: Validate structured response against NarrativeResponse schema.
        Step 4: Audit extracted numbers with hallucination whitelist guard.
        Step 5: Enforce sentence-boundary length truncation.
        Step 6: Return structured NarrativeResult.
        """
        # Step 0: Pre-flight checks
        if not manifest.is_usable:
            return NarrativeResult(
                narrative=None,
                source_insight_ids=[],
                is_synthesized=False,
                discarded_reason="manifest_not_usable",
                tier=2,
            )

        if len(template_insights) < self.config.min_template_insights:
            return NarrativeResult(
                narrative=None,
                source_insight_ids=[i.id for i in template_insights],
                is_synthesized=False,
                discarded_reason="insufficient_anchors",
                tier=2,
            )

        # Step 1: Build the prompt
        prompt = self._build_prompt(manifest, template_insights)

        # Step 2: Call Gemini with structured JSON output and retries
        call_config = types.GenerateContentConfig(
            temperature=self.config.temperature,
            max_output_tokens=self.config.max_output_tokens,
            response_mime_type="application/json",
            response_schema=NarrativeResponse,
        )

        response_text: str | None = None
        retries = 0
        rate_limit_retried = False

        while retries <= self.config.max_retries:
            try:
                response = self._client.models.generate_content(
                    model=self.config.model,
                    contents=prompt,
                    config=call_config,
                )
                response_text = response.text
                break
            except Exception as exc:
                err_str = str(exc).lower()
                if "429" in err_str or "rate_limit" in err_str or "resource_exhausted" in err_str:
                    logger.warning("Gemini API rate limit encountered: %s", exc)
                    if rate_limit_retried:
                        return NarrativeResult(
                            narrative=None,
                            source_insight_ids=[],
                            is_synthesized=False,
                            discarded_reason="api_error",
                            tier=2,
                        )
                    rate_limit_retried = True
                    retries += 1
                    continue

                retries += 1
                if retries > self.config.max_retries:
                    logger.error("Gemini API call failed after retries: %s", exc)
                    return NarrativeResult(
                        narrative=None,
                        source_insight_ids=[],
                        is_synthesized=False,
                        discarded_reason="api_error",
                        tier=2,
                    )

        if not response_text or not response_text.strip():
            return NarrativeResult(
                narrative=None,
                source_insight_ids=[],
                is_synthesized=False,
                discarded_reason="invalid_response",
                tier=2,
            )

        # Step 3: Parse and validate
        try:
            parsed = NarrativeResponse.model_validate_json(response_text)
        except Exception as exc:
            logger.warning("Invalid JSON or schema mismatch from Gemini: %s", exc)
            return NarrativeResult(
                narrative=None,
                source_insight_ids=[],
                is_synthesized=False,
                discarded_reason="invalid_response",
                tier=2,
            )

        # Step 4: Hallucination guard
        if not _check_narrative_hallucinations(parsed.narrative, manifest, template_insights):
            return NarrativeResult(
                narrative=None,
                source_insight_ids=parsed.cited_insight_ids,
                is_synthesized=False,
                discarded_reason="hallucinated_number",
                tier=2,
            )

        # Step 5: Truncate if too long
        narrative = _truncate_narrative(parsed.narrative, self.config.max_narrative_length)

        # Step 6: Return success
        return NarrativeResult(
            narrative=narrative,
            source_insight_ids=parsed.cited_insight_ids,
            is_synthesized=True,
            discarded_reason=None,
            tier=2,
        )

    def _build_prompt(self, manifest: FactManifest, template_insights: list[Insight]) -> str:
        """Construct the anchor-driven prompt for Gemini."""
        manifest_json = json.dumps(manifest.model_dump(mode="json"), indent=2)
        insights_json = json.dumps(
            [
                {
                    "id": i.id,
                    "title": i.title,
                    "message": i.message,
                    "severity": i.severity.value,
                }
                for i in template_insights
            ],
            indent=2,
        )

        return (
            "You are a financial narrative writer. Your job is to weave the following VERIFIED FACTS\n"
            "into a short, coherent paragraph (3-5 sentences) that a user can act on.\n\n"
            "RULES (violating these will cause your output to be discarded):\n"
            "1. You MUST cite at least one fact using its ID in the `cited_insight_ids` field.\n"
            "2. You MUST NOT invent any number, merchant name, or category that is not present in the facts below.\n"
            '3. You MUST NOT contradict any fact. If a fact says DINING is 36%, you may not say "about 40%".\n'
            '4. Write in second person ("you"). Be direct and specific.\n'
            "5. Maximum 800 characters.\n\n"
            f"VERIFIED FACTS (JSON):\n{manifest_json}\n\n"
            f"TEMPLATE INSIGHTS (use these as anchors):\n{insights_json}\n\n"
            "Return JSON matching the schema:\n"
            "- narrative: your paragraph\n"
            "- cited_insight_ids: list of template insight IDs you referenced (at least 1)"
        )
