"""Unit tests for mandate keyword detection and auto-debit rail identification."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.analytics.recurring_detector import (
    MandateDetector,
    MandateRail,
    MandateSignal,
    _extract_counterparty,
    _extract_umrn,
    _normalize,
)
from src.cleaners.narration_cleaner import PaymentChannel


@pytest.fixture
def detector() -> MandateDetector:
    """Fixture providing a clean MandateDetector instance."""
    return MandateDetector()


class TestMandateSignalModel:
    """Test MandateSignal model immutability and property behaviors."""

    def test_signal_is_detected_true_for_known_rail(self) -> None:
        signal = MandateSignal(
            rail=MandateRail.NACH,
            confidence=0.95,
            matched_keyword="NACH DR",
            mandate_reference="HDFC12345678901234567890",
            counterparty="LIC",
            is_recurring_evidence=True,
        )
        assert signal.is_detected is True

    def test_signal_is_detected_false_for_unknown_rail(self) -> None:
        signal = MandateSignal(
            rail=MandateRail.UNKNOWN,
            confidence=0.0,
            matched_keyword=None,
            mandate_reference=None,
            counterparty=None,
            is_recurring_evidence=False,
        )
        assert signal.is_detected is False

    def test_signal_is_frozen_immutable(self) -> None:
        signal = MandateSignal(
            rail=MandateRail.NACH,
            confidence=0.95,
            is_recurring_evidence=True,
        )
        with pytest.raises(ValidationError):
            signal.confidence = 0.50  # type: ignore[misc]


class TestHelperFunctions:
    """Test private pure helper functions for normalization and extraction."""

    def test_normalize_empty_and_whitespace(self) -> None:
        assert _normalize("") == ""
        assert _normalize("   \u00a0 \u200b  ") == ""

    def test_normalize_case_and_spacing(self) -> None:
        assert _normalize("nach  dr   hdfc0001\u00a0") == "NACH DR HDFC0001"

    def test_extract_umrn_valid_lengths(self) -> None:
        # Standard 20-char UMRN
        assert _extract_umrn("NACH DR HDFC0000000000123456", 7) == "HDFC0000000000123456"
        # 24-char bank prefixed UMRN
        assert _extract_umrn("NACH DR HDFC12345678901234567890", 7) == "HDFC12345678901234567890"
        # Truncated 18-char UMRN
        assert _extract_umrn("NACH DR HDFC12345678901234", 7) == "HDFC12345678901234"
        # Short token (11-char) is not a UMRN
        assert _extract_umrn("NACH DR HDFC0000001", 7) is None

    def test_extract_counterparty_stops_at_digits_and_noise(self) -> None:
        # Trailing noise word PREMIUM stripped
        assert _extract_counterparty("NACH DR LIC PREMIUM", 7) == "LIC"
        # Multi-word counterparty
        assert _extract_counterparty("ECS DR ABC INSURANCE", 6) == "ABC INSURANCE"
        # Trailing noise SIP stripped
        assert _extract_counterparty("SI/ HDFC MUTUAL FUND SIP", 3) == "HDFC MUTUAL FUND"


class TestMandateDetectorRails:
    """Unit tests for mandate rail detection and edge cases."""

    def test_nach_basic(self, detector: MandateDetector) -> None:
        """NACH basic: detect('NACH DR HDFC0000001') -> rail=NACH, confidence=0.95, is_recurring_evidence=True."""
        signal = detector.detect("NACH DR HDFC0000001")
        assert signal.rail == MandateRail.NACH
        assert signal.confidence == 0.95
        assert signal.is_recurring_evidence is True
        assert signal.matched_keyword == "NACH DR"
        assert signal.mandate_reference is None
        assert signal.is_detected is True

    def test_nach_with_umrn(self, detector: MandateDetector) -> None:
        """NACH with UMRN: detect('NACH DR HDFC12345678901234567890 LIC PREMIUM') -> mandate_reference, counterparty='LIC'."""
        signal = detector.detect("NACH DR HDFC12345678901234567890 LIC PREMIUM")
        assert signal.rail == MandateRail.NACH
        assert signal.confidence == 0.95
        assert signal.is_recurring_evidence is True
        assert signal.mandate_reference == "HDFC12345678901234567890"
        assert signal.counterparty == "LIC"

    def test_nach_enach_variant(self, detector: MandateDetector) -> None:
        signal = detector.detect("ENACH DEBIT TATA POWER CO")
        assert signal.rail == MandateRail.NACH
        assert signal.confidence == 0.95
        assert signal.is_recurring_evidence is True
        assert signal.counterparty == "TATA POWER CO"

    def test_ecs(self, detector: MandateDetector) -> None:
        """ECS: detect('ECS DR ABC INSURANCE') -> rail=ECS, counterparty contains ABC."""
        signal = detector.detect("ECS DR ABC INSURANCE")
        assert signal.rail == MandateRail.ECS
        assert signal.confidence == 0.90
        assert signal.is_recurring_evidence is True
        assert signal.counterparty is not None
        assert "ABC" in signal.counterparty

    def test_upi_autopay(self, detector: MandateDetector) -> None:
        """UPI AutoPay: detect('UPI AUTOPAY NETFLIX') -> rail=UPI_AUTOPAY."""
        signal = detector.detect("UPI AUTOPAY NETFLIX")
        assert signal.rail == MandateRail.UPI_AUTOPAY
        assert signal.confidence == 0.90
        assert signal.is_recurring_evidence is True
        assert signal.counterparty == "NETFLIX"

    def test_upi_autopay_via_channel(self, detector: MandateDetector) -> None:
        """UPI AutoPay via channel: detect('AUTOPAY NETFLIX', channel=PaymentChannel.UPI) -> rail=UPI_AUTOPAY."""
        signal = detector.detect("AUTOPAY NETFLIX", channel=PaymentChannel.UPI)
        assert signal.rail == MandateRail.UPI_AUTOPAY
        assert signal.confidence == 0.90
        assert signal.is_recurring_evidence is True
        assert signal.counterparty == "NETFLIX"

    def test_upi_autopay_with_vpa_and_reference(self, detector: MandateDetector) -> None:
        signal = detector.detect("UPI/AUTOPAY/123456789012/netflix@icici/Subscription")
        assert signal.rail == MandateRail.UPI_AUTOPAY
        assert signal.confidence == 0.90
        assert signal.mandate_reference == "123456789012"
        assert signal.counterparty == "NETFLIX"

    def test_si(self, detector: MandateDetector) -> None:
        """SI: detect('SI/ HDFC MUTUAL FUND SIP') -> rail=STANDING_INSTRUCTION."""
        signal = detector.detect("SI/ HDFC MUTUAL FUND SIP")
        assert signal.rail == MandateRail.STANDING_INSTRUCTION
        assert signal.confidence == 0.85
        assert signal.is_recurring_evidence is True
        assert signal.counterparty == "HDFC MUTUAL FUND"

    def test_standing_instruction_phrase(self, detector: MandateDetector) -> None:
        signal = detector.detect("STANDING INSTRUCTION TO HOME LOAN A/C")
        assert signal.rail == MandateRail.STANDING_INSTRUCTION
        assert signal.confidence == 0.85
        assert signal.is_recurring_evidence is True

    def test_sip_counterparty_extraction(self, detector: MandateDetector) -> None:
        signal = detector.detect("NIPPON INDIA GROWTH FUND SIP")
        assert signal.rail == MandateRail.STANDING_INSTRUCTION
        assert signal.confidence == 0.85
        assert signal.counterparty == "NIPPON INDIA GROWTH FUND"

    def test_si_false_positive_sbi(self, detector: MandateDetector) -> None:
        """SI false positive: detect('SBI CREDIT CARD PAYMENT') -> rail=UNKNOWN (must not match SI inside SBI)."""
        signal = detector.detect("SBI CREDIT CARD PAYMENT")
        assert signal.rail == MandateRail.UNKNOWN
        assert signal.confidence == 0.0
        assert signal.is_recurring_evidence is False
        assert signal.is_detected is False

    def test_si_false_positive_simple_and_signature(self, detector: MandateDetector) -> None:
        assert detector.detect("SIMPLE STORE PURCHASE").rail == MandateRail.UNKNOWN
        assert detector.detect("SIGNATURE SALON SERVICES").rail == MandateRail.UNKNOWN

    def test_generic_autopay_weak(self, detector: MandateDetector) -> None:
        """Generic AUTOPAY weak: detect('AUTOPAY SETUP FEE', channel=PaymentChannel.POS) -> rail=UNKNOWN."""
        signal = detector.detect("AUTOPAY SETUP FEE", channel=PaymentChannel.POS)
        assert signal.rail == MandateRail.UNKNOWN
        assert signal.confidence == 0.0
        assert signal.is_recurring_evidence is False
        assert signal.is_detected is False

    def test_bare_autopay_without_channel(self, detector: MandateDetector) -> None:
        signal = detector.detect("AUTOPAY NETFLIX")
        assert signal.rail == MandateRail.UNKNOWN
        assert signal.confidence == 0.0
        assert signal.is_recurring_evidence is False

    def test_empty_input(self, detector: MandateDetector) -> None:
        """Empty input: detect('') -> UNKNOWN, no exception."""
        signal = detector.detect("")
        assert signal.rail == MandateRail.UNKNOWN
        assert signal.confidence == 0.0
        assert signal.is_recurring_evidence is False
        assert signal.matched_keyword is None
        assert signal.mandate_reference is None
        assert signal.counterparty is None

    def test_whitespace_and_non_breaking_spaces(self, detector: MandateDetector) -> None:
        signal = detector.detect("   \u00a0 \u200b  ")
        assert signal.rail == MandateRail.UNKNOWN
        assert signal.confidence == 0.0

    def test_regular_upi_not_flagged(self, detector: MandateDetector) -> None:
        """Regular UPI not flagged: detect('UPI/P2M/123456/swiggy@ybl/Order') -> UNKNOWN (no AUTOPAY token)."""
        signal = detector.detect("UPI/P2M/123456/swiggy@ybl/Order")
        assert signal.rail == MandateRail.UNKNOWN
        assert signal.confidence == 0.0
        assert signal.is_recurring_evidence is False
        assert signal.is_detected is False

    def test_card_e_mandate(self, detector: MandateDetector) -> None:
        """Card e-mandate: detect('CARD E-MANDATE NETFLIX') -> rail=CARD_EMANDATE."""
        signal = detector.detect("CARD E-MANDATE NETFLIX")
        assert signal.rail == MandateRail.CARD_EMANDATE
        assert signal.confidence == 0.80
        assert signal.is_recurring_evidence is True
        assert signal.counterparty == "NETFLIX"

    def test_multiple_rails_in_one_narration(self, detector: MandateDetector) -> None:
        """Multiple rails in one narration: NACH DR UPI AUTOPAY -> first match (NACH) wins."""
        signal = detector.detect("NACH DR UPI AUTOPAY")
        assert signal.rail == MandateRail.NACH
        assert signal.confidence == 0.95
        assert signal.is_recurring_evidence is True

    def test_batch_nach_line(self, detector: MandateDetector) -> None:
        """Batch NACH line: NACH DR: HDFC0000001 BATCH 20240115 -> rail=NACH, mandate_reference=None."""
        signal = detector.detect("NACH DR: HDFC0000001 BATCH 20240115")
        assert signal.rail == MandateRail.NACH
        assert signal.confidence == 0.95
        assert signal.mandate_reference is None
        assert signal.is_recurring_evidence is True
