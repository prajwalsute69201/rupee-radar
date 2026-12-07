"""Narration cleaning, channel classification, and entity resolution layer.

This module cleans raw Indian bank narration strings (UPI, NEFT, RTGS, IMPS, POS, ATM)
into human-readable descriptions, extracts counterparties and reconciliation references
(UTRs, UPI refs), and provides best-effort category hints.

Design Principles:
1. Rail-Specific Extractors over Monolithic Regex:
   Indian payment rails adhere to distinct structural rules (UPI follows NPCI layouts,
   NEFT/RTGS adheres to RBI 22-char UTR rules, POS adheres to ISO 8583 terminal formats).
   Dedicated rail parsers capture structured components accurately without false positives.
2. Reconciliation Key Preservation:
   References (UTR, UPI RRN, IMPS reference numbers) are vital for ledger reconciliation.
   They are extracted into dedicated structured fields and optionally referenced in cleaned strings.
3. Immutability & Auditability:
   `NarrationResult` is a frozen Pydantic model retaining the un-sanitized `raw` string
   alongside normalized fields for end-to-end traceability.
4. Stdlib-Only:
   Avoids heavyweight external grammar libraries (e.g. Panini). Compact, deterministic regex
   and string processing ensure rapid execution and zero-dependency portability.
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.models.transaction import TransactionCategory


class PaymentChannel(StrEnum):
    """Recognized payment and settlement rail channels."""

    UPI = "UPI"
    NEFT = "NEFT"
    RTGS = "RTGS"
    IMPS = "IMPS"
    POS = "POS"
    ATM = "ATM"
    NACH = "NACH"
    CHEQUE = "CHEQUE"
    BANK_CHARGE = "BANK_CHARGE"
    INTEREST = "INTEREST"
    OTHER = "OTHER"


class NarrationResult(BaseModel):
    """Structured extraction outcome from a raw statement narration string."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw: str = Field(description="Original, uncleaned narration string for auditability")
    cleaned: str = Field(description="Normalized, human-readable transaction description")
    channel: PaymentChannel = Field(description="Identified payment rail or transaction channel")
    counterparty: str | None = Field(
        default=None,
        description="Extracted counterparty, payee, or merchant entity name (best-effort)",
    )
    reference: str | None = Field(
        default=None,
        description="Reconciliation reference: UTR, UPI RRN, IMPS reference, or cheque number",
    )
    vpa: str | None = Field(
        default=None,
        description="UPI Virtual Payment Address (e.g., merchant@bank), if applicable",
    )
    category_hint: TransactionCategory | None = Field(
        default=None,
        description="Preliminary category classification suggested by transaction keywords",
    )

    @property
    def has_reference(self) -> bool:
        """Return True if a reconciliation reference number was successfully extracted."""
        return self.reference is not None


# VPA extraction pattern (e.g. swiggy@okaxis, user@upi)
VPA_PATTERN: re.Pattern[str] = re.compile(r"\b([a-zA-Z0-9._-]+@[a-zA-Z]+)\b")

# 12-digit numeric reference (typical for UPI RRN and IMPS)
REF_12_DIGIT_PATTERN: re.Pattern[str] = re.compile(r"\b(\d{12})\b")

# NEFT/RTGS UTR pattern: 4 uppercase letters followed by 10 to 18 alphanumerics, or 16-22 alphanumerics
UTR_PATTERN: re.Pattern[str] = re.compile(r"\b([A-Z]{4}[0-9A-Z]{10,18}|[0-9A-Z]{16,22})\b")

# Category keyword signatures
CATEGORY_KEYWORDS: list[tuple[re.Pattern[str], TransactionCategory]] = [
    (
        re.compile(
            r"\b(SWIGGY|ZOMATO|RESTAURANT|REST|CAFE|DINING|FOOD|MCDONALDS?|DOMINOS?|STARBUCKS|CHAAYOS|BURGER)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.DINING,
    ),
    (
        re.compile(
            r"\b(UBER|OLA|METRO|IRCTC|RAILWAYS?|FLIGHT|AIRLINES?|FUEL|PETROL|DIESEL|HPCL|BPCL|IOCL)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.TRANSPORT,
    ),
    (
        re.compile(
            r"\b(BIGBASKET|GROFERS?|BLINKIT|ZEPTO|DMART|SUPERMARKET|GROCER(?:Y|IES)|NATURES BASKET)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.GROCERIES,
    ),
    (
        re.compile(
            r"\b(AMAZON|AMZN|FLIPKART|MYNTRA|AJIO|NYKAA|MEESHO|RETAIL)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.SHOPPING,
    ),
    (
        re.compile(
            r"\b(ELECTRICITY|BROADBAND|RECHARGE|JIO|AIRTEL|VI\b|VODAFONE|BESCOM|TNEB|MSEDCL|WATER|GAS)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.UTILITIES,
    ),
    (
        re.compile(
            r"\b(SALARY|SAL CR|PAYROLL|STIPEND)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.INCOME,
    ),
    (
        re.compile(
            r"\b(RENT|HOUSE RENT|MAINTENANCE)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.RENT,
    ),
    (
        re.compile(
            r"\b(NETFLIX|SPOTIFY|HOTSTAR|PRIME VIDEO|BOOKMYSHOW|PVR|INOX|YOUTUBE)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.ENTERTAINMENT,
    ),
    (
        re.compile(
            r"\b(PHARMACY|APOLLO|1MG|MEDPLUS|HOSPITAL|CLINIC|DIAGNOSTICS?|DOCTOR)\b",
            re.IGNORECASE,
        ),
        TransactionCategory.HEALTHCARE,
    ),
]


def _detect_channel(cleaned_upper: str) -> PaymentChannel:
    """Identify payment channel rail ordered by prefix specificity."""
    # 1. UPI
    if re.match(r"^UPI[/-]", cleaned_upper) or cleaned_upper.startswith("UPI "):
        return PaymentChannel.UPI

    # 2. NEFT
    if re.match(r"^NEFT[\s:/-]", cleaned_upper):
        return PaymentChannel.NEFT

    # 3. RTGS
    if re.match(r"^RTGS[\s:/-]", cleaned_upper):
        return PaymentChannel.RTGS

    # 4. IMPS
    if re.match(r"^IMPS[\s:/-]", cleaned_upper):
        return PaymentChannel.IMPS

    # 5. POS
    if (
        re.match(r"^POS[\s/:-]", cleaned_upper)
        or "POS PURCHASE" in cleaned_upper
        or "POS DEBIT" in cleaned_upper
        or "POS CR" in cleaned_upper
    ):
        return PaymentChannel.POS

    # 6. ATM
    if (
        re.match(r"^ATM[\s/-]", cleaned_upper)
        or "ATM-CASH" in cleaned_upper
        or "ATM CASH" in cleaned_upper
    ):
        return PaymentChannel.ATM

    # 7. NACH / ACH / ECS
    if re.match(r"^(NACH|ACH|ECS)[\s/-]", cleaned_upper):
        return PaymentChannel.NACH

    # 8. Cheque
    if re.match(r"^(CHQ|CLG|CHEQUE)[\s/-]", cleaned_upper):
        return PaymentChannel.CHEQUE

    # 9. Bank Charges
    if re.search(r"\b(CHGS?|SC|GST|CHARGES?|FEES?)\b", cleaned_upper):
        return PaymentChannel.BANK_CHARGE

    # 10. Interest
    if re.search(r"\b(INT|INTEREST)\b", cleaned_upper):
        return PaymentChannel.INTEREST

    return PaymentChannel.OTHER


def _clean_merchant_text(text: str) -> str:
    """Clean and normalize raw merchant or counterparty text fragments."""
    # Replace common delimiters with space
    cleaned = re.sub(r"[/_\-*.]+", " ", text).strip()
    # Strip leading/trailing digits or code words
    cleaned = re.sub(r"^\d+\s*", "", cleaned)
    cleaned = re.sub(r"\s*\d+$", "", cleaned)
    # Title-case clean words
    words = [w.capitalize() for w in cleaned.split() if w]
    return " ".join(words)


def _extract_upi(
    cleaned: str,
) -> tuple[str | None, str | None, str | None]:
    """Extract VPA, reference, and counterparty from UPI narration."""
    vpa: str | None = None
    reference: str | None = None
    counterparty: str | None = None

    vpa_match = VPA_PATTERN.search(cleaned)
    if vpa_match:
        vpa = vpa_match.group(1).lower()

    ref_match = REF_12_DIGIT_PATTERN.search(cleaned)
    if ref_match:
        reference = ref_match.group(1)

    # Derive counterparty
    if vpa:
        prefix = vpa.split("@")[0]
        # If prefix contains letters, clean and use it
        letters_only = re.sub(r"[^a-zA-Z]", "", prefix)
        if len(letters_only) >= 3:
            counterparty = _clean_merchant_text(prefix)

    # If counterparty still not found or VPA prefix was purely numeric, inspect segments
    if not counterparty:
        parts = [p.strip() for p in re.split(r"[/_-]", cleaned) if p.strip()]
        # Skip generic protocol tokens
        tokens_to_skip = {"UPI", "P2M", "P2P", "DR", "CR", "PAYMENT", "REF"}
        candidate_parts = [
            p
            for p in parts
            if p.upper() not in tokens_to_skip
            and not p.isdigit()
            and "@" not in p
            and len(re.sub(r"[^a-zA-Z]", "", p)) >= 3
        ]
        if candidate_parts:
            counterparty = _clean_merchant_text(candidate_parts[0])

    return vpa, reference, counterparty


def _extract_neft_rtgs(
    cleaned: str,
) -> tuple[str | None, str | None]:
    """Extract UTR reference and beneficiary/remitter counterparty from NEFT/RTGS."""
    reference: str | None = None
    counterparty: str | None = None

    # Strip channel prefix
    body = re.sub(r"(?i)^(?:NEFT|RTGS)[\s:/-]*(?:CR[:\s]*|DR[:\s]*)?", "", cleaned).strip()

    utr_match = UTR_PATTERN.search(body)
    if utr_match:
        reference = utr_match.group(1)
        # Counterparty is typically located after the UTR
        after_utr = body[utr_match.end() :].strip()
        # Remove trailing invoice or payment codes (e.g., INV-2024-001, BILL-01)
        after_utr = re.sub(r"(?i)\s*(?:INV|BILL|TXN|REF)[-_/\dA-Z\s]*$", "", after_utr).strip()
        if after_utr and len(re.sub(r"[^a-zA-Z]", "", after_utr)) >= 2:
            counterparty = _clean_merchant_text(after_utr)
    else:
        # Fallback if UTR was truncated
        cleaned_body = re.sub(r"(?i)\s*(?:INV|BILL|TXN|REF)[-_/\dA-Z\s]*$", "", body).strip()
        if cleaned_body and len(re.sub(r"[^a-zA-Z]", "", cleaned_body)) >= 3:
            counterparty = _clean_merchant_text(cleaned_body)

    return reference, counterparty


def _extract_imps(
    cleaned: str,
) -> tuple[str | None, str | None]:
    """Extract IMPS reference and counterparty."""
    reference: str | None = None
    counterparty: str | None = None

    ref_match = re.search(r"\b(\d{10,12})\b", cleaned)
    if ref_match:
        reference = ref_match.group(1)
        # Find first alphabetic sequence after reference
        after_ref = cleaned[ref_match.end() :].strip()
        alpha_parts = [p for p in re.split(r"[/_-]", after_ref) if p.strip()]
        for part in alpha_parts:
            letters = re.sub(r"[^a-zA-Z]", "", part)
            # Truncation check: if <= 3 characters, discard partial fragments
            if len(letters) > 3:
                counterparty = _clean_merchant_text(part)
                break
    else:
        # Without reference, attempt extracting alphabetic fragment
        body = re.sub(r"(?i)^IMPS[\s:/-]*(?:P2A|P2P|CR|DR)?[\s:/-]*", "", cleaned).strip()
        if len(re.sub(r"[^a-zA-Z]", "", body)) > 3:
            counterparty = _clean_merchant_text(body)

    return reference, counterparty


def _extract_pos(cleaned: str) -> str | None:
    """Extract merchant counterparty from POS narration, stripping network and terminal noise."""
    # Strip leading POS prefixes
    stripped = re.sub(r"(?i)^POS\s+(?:PURCHASE|DEBIT|CR)?\s*", "", cleaned).strip()
    stripped = re.sub(r"(?i)^POS[-/:]\s*", "", stripped).strip()

    # Strip network keywords and card fragments
    stripped = re.sub(
        r"(?i)\b(?:VISA|MASTER(?:CARD)?|RUPAY|MAESTRO|AMEX|DDA)\b", "", stripped
    ).strip()
    stripped = re.sub(r"\b\d{4}\b", "", stripped).strip()

    # Strip trailing terminal ID / city codes like US*Z34H9K2L0 or BANGALORE IN
    stripped = re.sub(r"\s*[A-Z]{2}\*[A-Z0-9]+.*$", "", stripped).strip()
    stripped = re.sub(r"\s+\d{6,}.*$", "", stripped).strip()

    letters = re.sub(r"[^a-zA-Z]", "", stripped)
    if len(letters) >= 2:
        return _clean_merchant_text(stripped)
    return None


def _extract_category_hint(cleaned: str) -> TransactionCategory | None:
    """Detect preliminary TransactionCategory based on domain keywords."""
    for pattern, category in CATEGORY_KEYWORDS:
        if pattern.search(cleaned):
            return category
    return None


def clean_narration(raw: str, *, preserve_reference: bool = True) -> NarrationResult:
    """Transform raw bank statement narration into clean, structured, and auditable components.

    Pipeline:
    1. Pre-clean: Strip whitespace, non-breaking spaces (\u00a0), zero-width characters,
       and embedded line breaks.
    2. Payment Channel Classification: Identify specific transaction rail (UPI, NEFT,
       RTGS, IMPS, POS, ATM, NACH, etc.).
    3. Rail-Specific Extraction: Extract structured metadata (VPA, reconciliation references,
       counterparties) according to rail conventions.
    4. Cleaned Description Synthesis: Assemble human-readable summary while preserving
       reference keys for reconciliation.
    5. Category Hinting: Suggest preliminary transaction categories based on merchant signatures.

    Args:
        raw: Raw narration string from statement export.
        preserve_reference: When True, appends reference summary [ref: XXXXXXXX...]
            to the cleaned description string.

    Returns:
        Immutable NarrationResult containing cleaned text, payment rail, and extracted entities.
    """
    # Step 1: Pre-clean
    cleaned = unicodedata.normalize("NFKC", raw)
    cleaned = cleaned.replace("\u00a0", " ").replace("\u200b", "").strip()
    cleaned = re.sub(r"[\r\n]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned:
        return NarrationResult(
            raw=raw,
            cleaned="Unknown transaction",
            channel=PaymentChannel.OTHER,
            counterparty=None,
            reference=None,
            vpa=None,
            category_hint=None,
        )

    # Step 2: Channel Detection
    cleaned_upper = cleaned.upper()
    channel = _detect_channel(cleaned_upper)

    # Step 3: Channel-Specific Entity Extraction
    vpa: str | None = None
    reference: str | None = None
    counterparty: str | None = None

    if channel == PaymentChannel.UPI:
        vpa, reference, counterparty = _extract_upi(cleaned)
    elif channel in (PaymentChannel.NEFT, PaymentChannel.RTGS):
        reference, counterparty = _extract_neft_rtgs(cleaned)
    elif channel == PaymentChannel.IMPS:
        reference, counterparty = _extract_imps(cleaned)
    elif channel == PaymentChannel.POS:
        counterparty = _extract_pos(cleaned)
    elif channel == PaymentChannel.ATM:
        # ATMs have no merchant/person counterparty
        counterparty = None
        # Extract terminal reference if present
        ref_match = re.search(r"\b(\d{6,12})\b", cleaned)
        if ref_match:
            reference = ref_match.group(1)
    elif channel == PaymentChannel.NACH:
        body = re.sub(r"(?i)^(?:NACH|ACH|ECS)[\s/-]*(?:CR|DR)?[\s/-]*", "", cleaned).strip()
        ref_match = re.search(r"\b(\d{6,16})\b", body)
        if ref_match:
            reference = ref_match.group(1)
        cleaned_body = re.sub(r"\b\d{6,16}\b", "", body).strip()
        if len(re.sub(r"[^a-zA-Z]", "", cleaned_body)) >= 3:
            counterparty = _clean_merchant_text(cleaned_body)
    elif channel == PaymentChannel.CHEQUE:
        chq_match = re.search(r"\b(\d{6})\b", cleaned)
        if chq_match:
            reference = chq_match.group(1)
        body = re.sub(r"(?i)^(?:CHQ|CLG|CHEQUE)[\s/-]*(?:NO[:.\s]*)?", "", cleaned).strip()
        cleaned_body = re.sub(r"\b\d{6}\b", "", body).strip()
        if len(re.sub(r"[^a-zA-Z]", "", cleaned_body)) >= 3:
            counterparty = _clean_merchant_text(cleaned_body)
    elif channel == PaymentChannel.BANK_CHARGE:
        counterparty = None
    elif channel == PaymentChannel.INTEREST:
        counterparty = None
    else:
        # OTHER: Best effort cleanup
        cleaned_letters = re.sub(r"[^a-zA-Z]", "", cleaned)
        if len(cleaned_letters) >= 3:
            counterparty = _clean_merchant_text(cleaned)

    # Step 4: Build Cleaned Description
    if counterparty:
        base_desc = f"{counterparty} ({channel.value})"
    else:
        # Channel-specific fallbacks
        if channel == PaymentChannel.ATM:
            base_desc = "ATM cash withdrawal"
        elif channel == PaymentChannel.UPI:
            base_desc = "UPI payment"
        elif channel == PaymentChannel.NEFT:
            base_desc = "NEFT transfer"
        elif channel == PaymentChannel.RTGS:
            base_desc = "RTGS transfer"
        elif channel == PaymentChannel.IMPS:
            base_desc = "IMPS transfer"
        elif channel == PaymentChannel.POS:
            base_desc = "Card transaction"
        elif channel == PaymentChannel.NACH:
            base_desc = "NACH mandate"
        elif channel == PaymentChannel.CHEQUE:
            base_desc = "Cheque payment"
        elif channel == PaymentChannel.BANK_CHARGE:
            charge_name = re.sub(r"(?i)^CHGS?[:\s]*", "", cleaned).strip().title()
            base_desc = charge_name or "Bank Charges"
        elif channel == PaymentChannel.INTEREST:
            base_desc = cleaned.strip().title() or "Interest Credit"
        else:
            base_desc = cleaned.strip().title() or "Unknown transaction"

    if reference and preserve_reference:
        ref_prefix = reference[:8]
        cleaned_desc = f"{base_desc} [ref: {ref_prefix}...]"
    else:
        cleaned_desc = base_desc

    # Step 5: Category Hinting
    category_hint = _extract_category_hint(cleaned)

    # Step 6: Construct Final Result
    return NarrationResult(
        raw=raw,
        cleaned=cleaned_desc,
        channel=channel,
        counterparty=counterparty,
        reference=reference,
        vpa=vpa,
        category_hint=category_hint,
    )
