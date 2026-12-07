"""Unit tests for Indian transaction narration de-noising and entity extraction."""

from __future__ import annotations

from src.cleaners.narration_cleaner import (
    PaymentChannel,
    clean_narration,
)
from src.models.transaction import TransactionCategory


def test_clean_narration_upi() -> None:
    """Verify UPI narration parsing with NPCI VPA, 12-digit RRN, and counterparty."""
    raw = "UPI/P2M/123456789012/swiggy@okaxis/Food order"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.UPI
    assert res.vpa == "swiggy@okaxis"
    assert res.reference == "123456789012"
    assert res.has_reference is True
    assert res.counterparty is not None
    assert "Swiggy" in res.counterparty
    assert res.category_hint == TransactionCategory.DINING
    assert res.cleaned.startswith("Swiggy (UPI)")
    assert "[ref: 12345678...]" in res.cleaned


def test_clean_narration_neft() -> None:
    """Verify NEFT UTR extraction and corporate counterparty resolution."""
    raw = "NEFT CR:HDFC2268012345678 ABC CORP INV-2024-001"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.NEFT
    assert res.reference == "HDFC2268012345678"
    assert res.has_reference is True
    assert res.counterparty is not None
    assert "Abc Corp" in res.counterparty
    assert "Abc Corp (NEFT)" in res.cleaned
    assert "[ref: HDFC2268...]" in res.cleaned


def test_clean_narration_pos() -> None:
    """Verify POS card terminal noise stripping and merchant identification."""
    raw = "POS DEBIT VISA DDA 0423 AMZN MKTP US*Z34H9K2L0"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.POS
    assert res.counterparty is not None
    assert "Amzn" in res.counterparty or "Amazon" in res.counterparty
    assert res.category_hint == TransactionCategory.SHOPPING
    assert res.reference is None
    assert res.has_reference is False


def test_clean_narration_atm() -> None:
    """Verify ATM withdrawals have no merchant counterparty and fallback cleanly."""
    raw = "ATM-CASH/NEAR NATIONAL HAND/JAISAL/MER/0 10219"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.ATM
    assert res.counterparty is None
    assert res.cleaned == "ATM cash withdrawal"


def test_clean_narration_bank_charge() -> None:
    """Verify bank charges and statutory fee descriptions."""
    raw = "CHGS: SMS ALERT FEE"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.BANK_CHARGE
    assert res.counterparty is None
    assert res.category_hint is None
    assert "Sms Alert Fee" in res.cleaned


def test_clean_narration_empty_input() -> None:
    """Verify empty or whitespace-only strings return safe default without exception."""
    res_empty = clean_narration("")
    assert res_empty.cleaned == "Unknown transaction"
    assert res_empty.channel == PaymentChannel.OTHER
    assert res_empty.counterparty is None
    assert res_empty.reference is None

    res_spaces = clean_narration("   \u00a0\u200b   ")
    assert res_spaces.cleaned == "Unknown transaction"


def test_clean_narration_truncated_neft() -> None:
    """Verify truncated NEFT strings without valid UTR do not raise exceptions."""
    raw = "NEFT CR:TRUNC"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.NEFT
    assert res.reference is None
    assert res.has_reference is False


def test_clean_narration_category_hints() -> None:
    """Verify category suggestions across major merchant domains."""
    # Dining
    assert (
        clean_narration("UPI/ZOMATO/123456789012/ORDER").category_hint == TransactionCategory.DINING
    )
    assert clean_narration("POS CAFE COFFEE DAY").category_hint == TransactionCategory.DINING

    # Transport
    assert (
        clean_narration("UPI/UBER INDIA/123456789012/RIDE").category_hint
        == TransactionCategory.TRANSPORT
    )
    assert clean_narration("IRCTC TICKET BOOKING").category_hint == TransactionCategory.TRANSPORT
    assert clean_narration("HPCL PETROL PUMP").category_hint == TransactionCategory.TRANSPORT

    # Groceries
    assert clean_narration("BLINKIT COMMERCE").category_hint == TransactionCategory.GROCERIES
    assert clean_narration("DMART SUPERMARKET").category_hint == TransactionCategory.GROCERIES

    # Shopping
    assert clean_narration("FLIPKART INTERNET").category_hint == TransactionCategory.SHOPPING
    assert clean_narration("MYNTRA DESIGNS").category_hint == TransactionCategory.SHOPPING

    # Utilities
    assert clean_narration("AIRTEL PREPAID RECHARGE").category_hint == TransactionCategory.UTILITIES
    assert clean_narration("BESCOM ELECTRICITY BILL").category_hint == TransactionCategory.UTILITIES

    # Income
    assert clean_narration("NEFT SALARY CREDIT FOR JAN").category_hint == TransactionCategory.INCOME

    # Entertainment
    assert (
        clean_narration("NETFLIX SUBSCRIPTION").category_hint == TransactionCategory.ENTERTAINMENT
    )

    # Healthcare
    assert (
        clean_narration("APOLLO PHARMACY BANGALORE").category_hint == TransactionCategory.HEALTHCARE
    )

    # Rent
    assert clean_narration("HOUSE RENT PAYMENT").category_hint == TransactionCategory.RENT


def test_clean_narration_imps_truncation() -> None:
    """Verify short truncated IMPS names (<=3 letters) return counterparty=None."""
    raw_short = "IMPS/123456789012/RA"
    res_short = clean_narration(raw_short)
    assert res_short.channel == PaymentChannel.IMPS
    assert res_short.reference == "123456789012"
    assert res_short.counterparty is None

    raw_valid = "IMPS/123456789012/RAHUL SHARMA"
    res_valid = clean_narration(raw_valid)
    assert res_valid.channel == PaymentChannel.IMPS
    assert res_valid.reference == "123456789012"
    assert res_valid.counterparty is not None
    assert "Rahul Sharma" in res_valid.counterparty


def test_clean_narration_rtgs() -> None:
    """Verify RTGS channel classification and UTR reference extraction."""
    raw = "RTGS/HDFC2268012345678/GLOBAL VENDOR PVT LTD"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.RTGS
    assert res.reference == "HDFC2268012345678"
    assert res.counterparty is not None
    assert "Global Vendor" in res.counterparty


def test_clean_narration_nach() -> None:
    """Verify NACH ECS mandate classification and reference extraction."""
    raw = "NACH/HDFC LIFE INSURANCE/000123456789"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.NACH
    assert res.counterparty is not None
    assert "Hdfc Life Insurance" in res.counterparty
    assert res.reference == "000123456789"


def test_clean_narration_cheque() -> None:
    """Verify Cheque clearing extraction."""
    raw = "CHQ NO 123456 CLG MUMBAI CLEARING"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.CHEQUE
    assert res.reference == "123456"


def test_clean_narration_interest() -> None:
    """Verify interest credit classification."""
    raw = "SB INT RECEIVED FOR QUARTER"
    res = clean_narration(raw)

    assert res.channel == PaymentChannel.INTEREST
    assert res.counterparty is None
    assert "Sb Int Received" in res.cleaned


def test_clean_narration_preserve_reference_toggle() -> None:
    """Verify preserve_reference=False suppresses [ref: ...] suffix in cleaned string."""
    raw = "UPI/P2M/123456789012/swiggy@okaxis/Food order"
    res_with = clean_narration(raw, preserve_reference=True)
    assert "[ref: 12345678...]" in res_with.cleaned

    res_without = clean_narration(raw, preserve_reference=False)
    assert "[ref:" not in res_without.cleaned
    assert res_without.cleaned == "Swiggy (UPI)"
    # Structured field still preserves the full reference
    assert res_without.reference == "123456789012"
