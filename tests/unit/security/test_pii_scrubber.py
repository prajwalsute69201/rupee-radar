"""Unit tests for the DPDP-compliant deterministic PII scrubber."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from src.security import PIIPattern, PIIScrubber, ScrubResult


class TestPIIScrubberDefaultPatterns:
    """Core India-specific PII detection and false-positive prevention tests."""

    def setup_method(self) -> None:
        self.scrubber = PIIScrubber()

    def test_upi_vpa_redacted(self) -> None:
        result = self.scrubber.scrub("UPI/P2M/123456/swiggy@okaxis/Order")
        assert result.text == "UPI/P2M/123456/[REDACTED_UPI]/Order"
        assert result.redaction_count == 1
        assert result.redacted_types == {"UPI_VPA": 1}
        assert not result.is_clean

    def test_ifsc_redacted(self) -> None:
        result = self.scrubber.scrub("NEFT CR:HDFC0001234 ABC")
        assert result.text == "NEFT CR:[REDACTED_IFSC] ABC"
        assert result.redaction_count == 1
        assert result.redacted_types == {"IFSC": 1}
        assert not result.is_clean

    def test_phone_with_context_redacted(self) -> None:
        result = self.scrubber.scrub("PHONE 9876543210 payment")
        assert result.text == "PHONE [REDACTED_PHONE] payment"
        assert result.redaction_count == 1
        assert result.redacted_types == {"PHONE_IN": 1}
        assert not result.is_clean

    def test_phone_with_plus91_and_context_redacted(self) -> None:
        result = self.scrubber.scrub("CALL +91 9876543210 for info")
        assert result.text == "CALL [REDACTED_PHONE] for info"
        assert result.redaction_count == 1
        assert result.redacted_types == {"PHONE_IN": 1}

    def test_phone_without_context_not_redacted(self) -> None:
        raw = "Amount 9876543210"
        result = self.scrubber.scrub(raw)
        assert result.text == raw
        assert result.redaction_count == 0
        assert result.redacted_types == {}
        assert result.is_clean

    def test_pan_redacted(self) -> None:
        result = self.scrubber.scrub("PAN ABCDE1234F")
        assert result.text == "PAN [REDACTED_PAN]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"PAN": 1}

    def test_aadhaar_with_context_redacted(self) -> None:
        result = self.scrubber.scrub("Aadhaar 1234 5678 9012")
        assert result.text == "Aadhaar [REDACTED_AADHAAR]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"AADHAAR": 1}

    def test_aadhaar_without_context_not_redacted(self) -> None:
        raw = "1234 5678 9012"
        result = self.scrubber.scrub(raw)
        assert result.text == raw
        assert result.redaction_count == 0
        assert result.redacted_types == {}
        assert result.is_clean

    def test_account_with_context_redacted(self) -> None:
        result = self.scrubber.scrub("A/C 123456789012")
        assert result.text == "A/C [REDACTED_ACCT]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"ACCOUNT_NUMBER": 1}

    def test_amount_without_account_context_not_redacted(self) -> None:
        raw = "Amount 123456789"
        result = self.scrubber.scrub(raw)
        assert result.text == raw
        assert result.redaction_count == 0
        assert result.redacted_types == {}
        assert result.is_clean

    def test_card_number_redacted(self) -> None:
        result = self.scrubber.scrub("4111 1111 1111 1111")
        assert result.text == "[REDACTED_CARD]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"CARD_NUMBER": 1}

    def test_email_redacted(self) -> None:
        result = self.scrubber.scrub("user@example.com")
        assert result.text == "[REDACTED_EMAIL]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"EMAIL": 1}

    def test_email_and_upi_disambiguation_in_same_text(self) -> None:
        result = self.scrubber.scrub("Paid swiggy@okaxis receipt to user@example.com")
        assert result.text == "Paid [REDACTED_UPI] receipt to [REDACTED_EMAIL]"
        assert result.redaction_count == 2
        assert result.redacted_types == {"UPI_VPA": 1, "EMAIL": 1}

    def test_umrn_with_context_redacted(self) -> None:
        result = self.scrubber.scrub("NACH DR UMRN HDFC1234567890123456")
        assert result.text == "NACH DR UMRN [REDACTED_UMRN]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"UMRN": 1}

    def test_umrn_without_context_not_redacted(self) -> None:
        raw = "REF HDFC1234567890123456"
        result = self.scrubber.scrub(raw)
        assert result.text == raw
        assert result.is_clean

    def test_no_pii_clean(self) -> None:
        raw = "SWIGGY ORDER 123"
        result = self.scrubber.scrub(raw)
        assert result.text == raw
        assert result.redaction_count == 0
        assert result.redacted_types == {}
        assert result.is_clean

    def test_empty_input(self) -> None:
        result = self.scrubber.scrub("")
        assert result == ScrubResult(
            text="",
            redaction_count=0,
            redacted_types={},
            is_clean=True,
        )


class TestPIIScrubberEdgeCases:
    """Edge cases: context boundaries, dict scrubbing, re-scrubbing, and safety."""

    def setup_method(self) -> None:
        self.scrubber = PIIScrubber()

    def test_dict_scrubbing_recursive_preserves_keys_and_non_strings(self) -> None:
        payload = {
            "desc": "user@ybl",
            "amount": 100,
            "empty": None,
            "nested": {
                "email": "alice@example.org",
                "tags": ["IFSC HDFC0001234", 42, None],
            },
        }
        scrubbed = self.scrubber.scrub_dict(payload)
        assert scrubbed == {
            "desc": "[REDACTED_UPI]",
            "amount": 100,
            "empty": None,
            "nested": {
                "email": "[REDACTED_EMAIL]",
                "tags": ["IFSC [REDACTED_IFSC]", 42, None],
            },
        }
        # Original payload must remain untouched
        assert payload["desc"] == "user@ybl"

    def test_multiple_pii_types_aggregated(self) -> None:
        text = "UPI swiggy@okaxis NEFT HDFC0001234 PAN ABCDE1234F"
        result = self.scrubber.scrub(text)
        assert result.text == "UPI [REDACTED_UPI] NEFT [REDACTED_IFSC] PAN [REDACTED_PAN]"
        assert result.redaction_count == 3
        assert result.redacted_types == {"UPI_VPA": 1, "IFSC": 1, "PAN": 1}
        assert not result.is_clean

    def test_placeholder_rescrub_idempotent(self) -> None:
        result = self.scrubber.scrub("[REDACTED_UPI] [REDACTED_IFSC] [REDACTED_ACCT]")
        assert result.text == "[REDACTED_UPI] [REDACTED_IFSC] [REDACTED_ACCT]"
        assert result.redaction_count == 0
        assert result.redacted_types == {}
        assert result.is_clean

    def test_context_window_boundary(self) -> None:
        scrubber = PIIScrubber(context_window_chars=25)
        # "PHONE" is 37 chars before the number -> outside the 25-char window
        outside = "PHONE " + ("x" * 30) + " 9876543210"
        outside_result = scrubber.scrub(outside)
        assert outside_result.text == outside
        assert outside_result.is_clean

        # "PHONE" is 12 chars before the number -> inside the 25-char window
        inside = "PHONE " + ("x" * 5) + " 9876543210"
        inside_result = scrubber.scrub(inside)
        assert inside_result.text == "PHONE " + ("x" * 5) + " [REDACTED_PHONE]"
        assert inside_result.redaction_count == 1
        assert inside_result.redacted_types == {"PHONE_IN": 1}

    def test_context_keyword_word_boundary_prevents_slash_false_positive(self) -> None:
        # "a/c" must not match "a/b/c"
        raw = "a/b/c 123456789012"
        result = self.scrubber.scrub(raw)
        assert result.text == raw
        assert result.is_clean

    def test_invalid_pattern_raises_value_error_without_leaking_regex(self) -> None:
        bad_pattern = PIIPattern(
            name="BROKEN_RULE",
            pattern="[unclosed_secret_pattern",
            placeholder="[REDACTED_BROKEN]",
        )
        with pytest.raises(ValueError) as exc_info:
            PIIScrubber(patterns=[bad_pattern])
        message = str(exc_info.value)
        assert "BROKEN_RULE" in message
        assert "[unclosed_secret_pattern" not in message

    def test_negative_context_window_raises_value_error(self) -> None:
        with pytest.raises(ValueError):
            PIIScrubber(context_window_chars=-1)

    def test_thread_safety_concurrent_scrubbing(self) -> None:
        samples = [
            "UPI/P2M/123456/swiggy@okaxis/Order",
            "NEFT CR:HDFC0001234 ABC",
            "A/C 123456789012",
            "SWIGGY ORDER 123",
        ] * 25

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(self.scrubber.scrub, samples))

        assert len(results) == 100
        assert results[0].text == "UPI/P2M/123456/[REDACTED_UPI]/Order"
        assert results[1].text == "NEFT CR:[REDACTED_IFSC] ABC"
        assert results[2].text == "A/C [REDACTED_ACCT]"
        assert results[3].is_clean
