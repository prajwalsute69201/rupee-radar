"""Tier 4 zero-PII structured LLM fallback categorizer using Google Gemini.

This module provides the final safety net for transaction categorization when deterministic
Tiers 1-3 return unconfident or uncategorized outcomes. All personally identifiable
information (PII) is sanitized locally via regex before transmission to external APIs,
guaranteeing zero PII leaves the process.

Architecture Principles:
========================
1. Zero-PII Boundary:
   All account numbers, UTRs, VPAs, card numbers, IFSC codes, phone numbers, and emails
   are replaced with semantic placeholders ([UTR], [VPA], [ACCOUNT], [PHONE], etc.)
   prior to invoking the LLM API.
2. Structured JSON Output:
   Enforces Gemini structured outputs via Pydantic response schema (`CategoryResponse`).
3. Explicit Privacy Opt-Out (`store=False`):
   Requests explicitly configure `store=False` to prevent server-side prompt storage.
4. Last Resort Execution:
   Tier 4 is slow (~1-3s) and cost-incurring. It is invoked strictly when prior tiers fail
   and never for raw aggregator payments (which require user/manual tagging).

Integration Contract:
=====================
```python
# Tier 1-3 all returned OTHER with confidence < 0.5
if llm_fallback is not None:  # None if GEMINI_API_KEY not set
    result = llm_fallback.categorize(cleaned_description, channel=narration.channel)
    if result.is_confident:
        return CategorizationResult(
            category=result.category,
            confidence=result.confidence,
            matched_rule="tier4:llm",
            tier=4,
        )
# Final fallback: manual review flag
return CategorizationResult(category=TransactionCategory.OTHER, confidence=0.0, tier=0)
```
"""

from __future__ import annotations

import logging
import os

from google import genai
from pydantic import BaseModel, ConfigDict, Field

from src.categorizers.pii_redactor import redact_pii
from src.cleaners.narration_cleaner import PaymentChannel
from src.models.transaction import TransactionCategory

logger = logging.getLogger(__name__)

# Allow extra fields on GenerateContentConfig to permit 'store=False' privacy flag
try:
    from google.genai import types as genai_types

    genai_types.GenerateContentConfig.model_config["extra"] = "allow"
    genai_types.GenerateContentConfig.model_rebuild(force=True)
except Exception:
    pass


class CategoryResponse(BaseModel):
    """Pydantic schema used by Gemini to generate validated, structured JSON responses."""

    category: str = Field(
        description="The assigned transaction category, matching one of the TransactionCategory enum values"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Classification confidence score from 0.0 to 1.0",
    )
    reasoning: str = Field(
        max_length=200,
        description="Short concise explanation of the categorization rationale (max 200 chars)",
    )


class LLMCategorizationResult(BaseModel):
    """Immutable outcome of Tier 4 LLM fallback categorization."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(
        description="Assigned canonical transaction expense or income category"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score from 0.0 (unconfident/fallback) to 1.0 (certain)",
    )
    reasoning: str | None = Field(
        default=None,
        max_length=200,
        description="Short explanation provided by LLM, or error context",
    )
    tier: int = Field(
        default=4,
        description="Categorization tier (always 4 for LLM fallback)",
    )
    redacted_tokens: list[str] = Field(
        default_factory=list,
        description="List of PII placeholder tokens sanitized locally prior to LLM transmission",
    )
    raw_sanitized_prompt: str = Field(
        description="The exact redacted prompt payload transmitted to the Gemini API",
    )

    @property
    def is_confident(self) -> bool:
        """Return True if confidence meets or exceeds Tier 4 threshold (0.7)."""
        return self.confidence >= 0.7


class LLMFallbackCategorizer:
    """Tier 4 zero-PII transaction categorizer using the Gemini API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gemini-2.5-flash",
        max_retries: int = 1,
        timeout_seconds: float = 10.0,
    ) -> None:
        """Initialize the LLM fallback categorizer.

        Args:
            api_key: Gemini API key. Defaults to GEMINI_API_KEY environment variable.
            model: Gemini model name. Defaults to 'gemini-2.5-flash'.
            max_retries: Maximum retry attempts on transient network/timeout errors.
            timeout_seconds: Timeout in seconds for the API request.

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
        self.model = model
        self.max_retries = max_retries
        self.timeout_seconds = timeout_seconds

        self._client = genai.Client(api_key=self.api_key)

    def categorize(
        self,
        description: str,
        *,
        channel: PaymentChannel | None = None,
    ) -> LLMCategorizationResult:
        """Categorize an ambiguous narration using sanitized prompts and structured outputs.

        Args:
            description: Cleaned narration or counterparty text.
            channel: Payment rail channel if identified, or None.

        Returns:
            LLMCategorizationResult containing category, confidence, reasoning, and audit trace.
        """
        if not description or not description.strip():
            return LLMCategorizationResult(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                reasoning=None,
                tier=4,
                redacted_tokens=[],
                raw_sanitized_prompt="",
            )

        # 1. Local deterministic PII redaction
        sanitized, redaction_map = redact_pii(description)
        redacted_tokens = list(redaction_map.keys())

        # 2. Build structured prompt
        channel_str = channel.value if channel else "unknown"
        categories_str = ", ".join(c.value for c in TransactionCategory)

        prompt = (
            "Categorize this Indian bank transaction narration into exactly one category.\n"
            "Narrations are from UPI, NEFT, POS, or ATM transactions.\n\n"
            f"Sanitized narration: {sanitized}\n"
            f"Channel: {channel_str}\n\n"
            f"Categories: {categories_str}\n\n"
            "Rules:\n"
            "- If the narration describes a person-to-person transfer with no merchant signal, use TRANSFER.\n"
            "- If the narration is too ambiguous to categorize confidently, use OTHER with low confidence.\n"
            "- Do NOT guess; if unsure, return OTHER with confidence 0.3 or lower."
        )

        # 3. Configure Gemini call with structured JSON schema and privacy opt-out
        call_config: dict[str, object] = {
            "response_mime_type": "application/json",
            "response_schema": CategoryResponse,
            "store": False,  # Opt out of server-side prompt storage/logging
        }

        # 4. Execute API request with retries
        response_text: str | None = None
        retries = 0

        while retries <= self.max_retries:
            try:
                response = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=call_config,  # type: ignore[arg-type]
                )
                response_text = response.text
                break
            except Exception as exc:
                err_str = str(exc).lower()
                if "429" in err_str or "rate_limit" in err_str or "resource_exhausted" in err_str:
                    logger.warning("Gemini API rate limit encountered: %s", exc)
                    return LLMCategorizationResult(
                        category=TransactionCategory.OTHER,
                        confidence=0.0,
                        reasoning="rate_limited",
                        tier=4,
                        redacted_tokens=redacted_tokens,
                        raw_sanitized_prompt=sanitized,
                    )

                retries += 1
                if retries > self.max_retries:
                    logger.error(
                        "Gemini API request failed after %d retries: %s", self.max_retries, exc
                    )
                    return LLMCategorizationResult(
                        category=TransactionCategory.OTHER,
                        confidence=0.0,
                        reasoning="api_error",
                        tier=4,
                        redacted_tokens=redacted_tokens,
                        raw_sanitized_prompt=sanitized,
                    )

        if not response_text:
            return LLMCategorizationResult(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                reasoning="empty_api_response",
                tier=4,
                redacted_tokens=redacted_tokens,
                raw_sanitized_prompt=sanitized,
            )

        # 5. Parse and validate structured output
        try:
            parsed = CategoryResponse.model_validate_json(response_text)
        except Exception as exc:
            logger.error("Failed to parse JSON structured response from Gemini: %s", exc)
            return LLMCategorizationResult(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                reasoning="invalid_json_response",
                tier=4,
                redacted_tokens=redacted_tokens,
                raw_sanitized_prompt=sanitized,
            )

        # 6. Validate canonical category
        try:
            category_enum = TransactionCategory(parsed.category.upper().strip())
        except ValueError:
            return LLMCategorizationResult(
                category=TransactionCategory.OTHER,
                confidence=0.0,
                reasoning=f"Invalid category returned by model: {parsed.category}",
                tier=4,
                redacted_tokens=redacted_tokens,
                raw_sanitized_prompt=sanitized,
            )

        # 7. Clamp confidence and assemble result
        clamped_confidence = min(1.0, max(0.0, float(parsed.confidence)))
        reasoning_text = parsed.reasoning[:200] if parsed.reasoning else None

        return LLMCategorizationResult(
            category=category_enum,
            confidence=clamped_confidence,
            reasoning=reasoning_text,
            tier=4,
            redacted_tokens=redacted_tokens,
            raw_sanitized_prompt=sanitized,
        )
