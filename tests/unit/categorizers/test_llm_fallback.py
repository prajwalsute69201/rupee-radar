"""Unit tests for Tier 4 LLMFallbackCategorizer using Gemini API."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

from src.categorizers.llm_fallback import (
    CategoryResponse,
    LLMCategorizationResult,
    LLMFallbackCategorizer,
)
from src.cleaners.narration_cleaner import PaymentChannel
from src.models.transaction import TransactionCategory

# ==============================================================================
# Mocked Unit Tests (Fast, zero network, run unconditionally)
# ==============================================================================


def test_missing_api_key_raises_value_error() -> None:
    """Verify that missing API key raises ValueError referencing environment config."""
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(ValueError, match="GEMINI_API_KEY must be provided"):
            LLMFallbackCategorizer(api_key=None)


def test_empty_description_no_api_call() -> None:
    """Verify that empty or whitespace descriptions return OTHER without invoking API."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key")
        result = categorizer.categorize("   ")

        assert isinstance(result, LLMCategorizationResult)
        assert result.category == TransactionCategory.OTHER
        assert result.confidence == 0.0
        assert result.tier == 4
        assert result.raw_sanitized_prompt == ""
        mock_client.models.generate_content.assert_not_called()


def test_valid_gemini_json_response() -> None:
    """Verify that valid structured JSON responses from Gemini parse correctly."""
    valid_json = CategoryResponse(
        category="DINING",
        confidence=0.92,
        reasoning="Food delivery purchase at restaurant",
    ).model_dump_json()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = valid_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key")
        result = categorizer.categorize(
            "UPI/P2M/123456789012/swiggy@okaxis/food order",
            channel=PaymentChannel.UPI,
        )

        assert result.category == TransactionCategory.DINING
        assert result.confidence == 0.92
        assert result.reasoning == "Food delivery purchase at restaurant"
        assert result.tier == 4
        assert result.is_confident is True
        assert "[VPA]" in result.redacted_tokens
        assert "[REF]" in result.redacted_tokens
        assert "swiggy@okaxis" not in result.raw_sanitized_prompt
        assert "[VPA]" in result.raw_sanitized_prompt


def test_verify_store_false_configured() -> None:
    """Verify that store=False is explicitly configured in generate_content call."""
    valid_json = CategoryResponse(
        category="GROCERIES",
        confidence=0.85,
        reasoning="Supermarket grocery run",
    ).model_dump_json()

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = valid_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key")
        _ = categorizer.categorize("Kirana store payment")

        mock_client.models.generate_content.assert_called_once()
        _, call_kwargs = mock_client.models.generate_content.call_args
        config = call_kwargs.get("config")

        assert isinstance(config, dict)
        assert config.get("store") is False, "store=False must be explicitly configured"
        assert config.get("response_mime_type") == "application/json"


def test_invalid_category_returns_other() -> None:
    """Verify that an unknown category string returned by LLM defaults safely to OTHER."""
    invalid_json = (
        '{"category": "NON_EXISTENT_CATEGORY", "confidence": 0.95, "reasoning": "invented"}'
    )

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = invalid_json
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key")
        result = categorizer.categorize("Unknown purchase")

        assert result.category == TransactionCategory.OTHER
        assert result.confidence == 0.0
        assert "Invalid category" in str(result.reasoning)


def test_invalid_json_returns_other() -> None:
    """Verify that non-JSON response defaults safely to OTHER."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "This is plain text, not JSON"
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key")
        result = categorizer.categorize("Some payment")

        assert result.category == TransactionCategory.OTHER
        assert result.confidence == 0.0
        assert result.reasoning == "invalid_json_response"


def test_api_timeout_retry_and_fallback() -> None:
    """Verify retry behavior and graceful fallback to OTHER on API timeout."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = TimeoutError("Connection timed out")
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key", max_retries=1)
        result = categorizer.categorize("Payment narration")

        # 1 initial try + 1 retry = 2 calls
        assert mock_client.models.generate_content.call_count == 2
        assert result.category == TransactionCategory.OTHER
        assert result.confidence == 0.0
        assert result.reasoning == "api_error"


def test_rate_limit_fallback() -> None:
    """Verify that 429 / rate_limit returns OTHER with reasoning='rate_limited'."""
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = Exception(
            "429 Resource Exhausted: rate_limit"
        )
        mock_client_cls.return_value = mock_client

        categorizer = LLMFallbackCategorizer(api_key="test-fake-key", max_retries=1)
        result = categorizer.categorize("Payment narration")

        assert result.category == TransactionCategory.OTHER
        assert result.confidence == 0.0
        assert result.reasoning == "rate_limited"


# ==============================================================================
# Real API Tests (Skipped unless GEMINI_API_KEY is present in environment)
# ==============================================================================


@pytest.mark.slow
@pytest.mark.skipif(
    not os.getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY environment variable is not set",
)
def test_real_gemini_api_dining() -> None:
    """Test live classification against Gemini API for dining narration."""
    categorizer = LLMFallbackCategorizer()
    result = categorizer.categorize("UPI/P2M/[VPA]/swiggy food order", channel=PaymentChannel.UPI)

    assert result.category == TransactionCategory.DINING
    assert result.confidence >= 0.7
    assert result.is_confident is True
    assert result.tier == 4


@pytest.mark.slow
@pytest.mark.skipif(
    not os.getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY environment variable is not set",
)
def test_real_gemini_api_salary() -> None:
    """Test live classification against Gemini API for salary credit."""
    categorizer = LLMFallbackCategorizer()
    result = categorizer.categorize("NEFT CR salary payment", channel=PaymentChannel.NEFT)

    assert result.category == TransactionCategory.INCOME
    assert result.confidence >= 0.7
    assert result.is_confident is True
    assert result.tier == 4
