"""Unit tests for deterministic local PII detection and redaction."""

from __future__ import annotations

from src.categorizers.pii_redactor import redact_pii


def test_redact_utr_neft() -> None:
    """Verify that NEFT transaction references are detected and redacted."""
    raw = "NEFT CR:HDFC2268012345678 ABC CORP"
    sanitized, redaction_map = redact_pii(raw)

    assert sanitized == "[UTR] ABC CORP"
    assert "[UTR]" in redaction_map
    assert "HDFC2268012345678" in redaction_map["[UTR]"]


def test_redact_vpa_and_ref() -> None:
    """Verify that UPI VPAs and long reference numbers are both redacted."""
    raw = "UPI/P2M/123456789012/swiggy@okaxis/Food"
    sanitized, redaction_map = redact_pii(raw)

    assert sanitized == "UPI/P2M/[REF]/[VPA]/Food"
    assert "[VPA]" in redaction_map
    assert redaction_map["[VPA]"] == "swiggy@okaxis"
    assert "[REF]" in redaction_map
    assert redaction_map["[REF]"] == "123456789012"


def test_redact_phone_context() -> None:
    """Verify context-aware phone number redaction after PHONE/MOB markers."""
    raw = "PHONE 9876543210 payment"
    sanitized, redaction_map = redact_pii(raw)

    assert sanitized == "PHONE [PHONE] payment"
    assert "[PHONE]" in redaction_map
    assert redaction_map["[PHONE]"] == "9876543210"


def test_no_false_positive_amount() -> None:
    """Verify that transaction amounts with decimals are NOT redacted as references."""
    raw = "AMOUNT 1234.56"
    sanitized, redaction_map = redact_pii(raw)

    assert sanitized == "AMOUNT 1234.56"
    assert len(redaction_map) == 0


def test_redact_account_context() -> None:
    """Verify context-aware account number redaction after A/C markers."""
    raw = "A/C 123456789012 transfer"
    sanitized, redaction_map = redact_pii(raw)

    assert sanitized == "A/C [ACCOUNT] transfer"
    assert "[ACCOUNT]" in redaction_map
    assert redaction_map["[ACCOUNT]"] == "123456789012"


def test_redaction_map_keys_are_placeholders() -> None:
    """Verify that redaction_map keys are placeholder names, not original sensitive values."""
    raw = "NEFT CR:HDFC2268012345678 A/C 987654321098 payment to user@okicici"
    sanitized, redaction_map = redact_pii(raw)

    for placeholder in redaction_map.keys():
        assert placeholder.startswith("[") and placeholder.endswith("]")
        assert placeholder in sanitized


def test_redact_card_and_ifsc() -> None:
    """Verify that 16-digit card numbers and bank IFSC codes are redacted."""
    raw = "CARD 4111-2222-3333-4444 IFSC SBIN0001234"
    sanitized, redaction_map = redact_pii(raw)

    assert sanitized == "CARD [CARD] IFSC [IFSC]"
    assert "[CARD]" in redaction_map
    assert "[IFSC]" in redaction_map


def test_empty_input_no_error() -> None:
    """Verify that empty strings return empty sanitized text and empty redaction map."""
    sanitized, redaction_map = redact_pii("")
    assert sanitized == ""
    assert redaction_map == {}
