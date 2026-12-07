"""Mandate keyword identification layer for Indian auto-debit rails.

This module scans transaction narrations for Indian auto-debit rail signatures
(NACH, ECS, UPI AutoPay, Standing Instructions, Card e-mandates) and extracts structured
mandate signals (rail, confidence, mandate reference / UMRN, and counterparty).

Design Principles & Realities of Indian Auto-Debits:
1. Priority-Based Rail Specificity:
   Recurring payments in India run on distinct rails with different narration signatures:
   - NACH / eNACH (highest priority, confidence=0.95): National Automated Clearing House
     mandates managed via NPCI. Signatures include NACH DR, NACH DEBIT, ENACH, accompanied
     by a 20-character alphanumeric UMRN (Unique Mandate Reference Number).
   - ECS (legacy, confidence=0.90): Electronic Clearing Service, legacy clearing being
     phased out by RBI/NPCI in favour of NACH, but still present in older loan/utility statements.
   - UPI AutoPay (confidence=0.90): Mandate-based recurring debit on UPI rails. Requires an
     explicit AUTOPAY/MANDATE token or UPI channel context.
   - Standing Instructions / SIP (confidence=0.85): Bank-internal push debits and mutual fund
     Systematic Investment Plans. Requires strict token boundary checks to prevent false positives.
   - Card e-mandate (flag only, confidence=0.80): Reserved for card debit recurrence leaking
     into account statements.
2. Direct Mandate Signals vs. Recurrence Confirmation:
   Keyword identification provides a direct mandate prior (is_recurring_evidence=True)
   even on a single occurrence, whereas cadence analysis (Task 4.2+) confirms cadence and
   frequency across multiple historical observations.
3. Stateless & Zero-Dependency:
   Deterministic regex and string normalization using stdlib re and Pydantic v2.

Integration Contract (Downstream Recurrence Analysis):
    ```python
    # In a future RecurringAnalyzer (Task 4.2+):
    for transaction in transactions:
        signal = mandate_detector.detect(
            transaction.description,
            channel=transaction.channel if hasattr(transaction, "channel") else None,
        )
        if signal.is_recurring_evidence:
            # candidate for RecurringTransaction construction
            # group by (signal.counterparty or transaction.merchant, signal.rail)
            # then validate cadence/amount consistency across months
    ```
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.cleaners.narration_cleaner import PaymentChannel


class MandateRail(StrEnum):
    """Recognized auto-debit and recurring payment rails in India."""

    NACH = "NACH"
    ECS = "ECS"
    UPI_AUTOPAY = "UPI_AUTOPAY"
    STANDING_INSTRUCTION = "STANDING_INSTRUCTION"
    CARD_EMANDATE = "CARD_EMANDATE"
    UNKNOWN = "UNKNOWN"


class MandateSignal(BaseModel):
    """Structured signal output from bank narration mandate keyword detection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rail: MandateRail = Field(description="Identified auto-debit or mandate rail")
    confidence: float = Field(
        ge=0.0, le=1.0, description="Detection confidence score between 0.0 and 1.0"
    )
    matched_keyword: str | None = Field(
        default=None, description="The specific token or regex match that fired (for audit)"
    )
    mandate_reference: str | None = Field(
        default=None, description="Extracted mandate reference (e.g. UMRN or UPI RRN)"
    )
    counterparty: str | None = Field(
        default=None, description="Extracted merchant, biller, or beneficiary name"
    )
    is_recurring_evidence: bool = Field(
        default=False, description="True if the keyword itself strongly implies recurrence"
    )

    @property
    def is_detected(self) -> bool:
        """Return True if a known mandate rail was identified."""
        return self.rail != MandateRail.UNKNOWN


# Regular expressions for Indian mandate rail signatures
# 1. NACH: NACH DR, NACH DEBIT, NACH-CR, ENACH, E-NACH, or standalone NACH
NACH_PATTERN: re.Pattern[str] = re.compile(
    r"\b(E-?NACH|NACH[\s/:-]?(?:DR|DEBIT|CR|CREDIT)|NACH)\b",
    re.IGNORECASE,
)

# 2. ECS: ECS DR, ECS DEBIT, ECS-CR, or standalone ECS
ECS_PATTERN: re.Pattern[str] = re.compile(
    r"\b(ECS[\s/:-]?(?:DR|DEBIT|CR|CREDIT)|ECS)\b",
    re.IGNORECASE,
)

# 3. UPI AutoPay: Explicit UPI AutoPay tokens
UPI_AUTOPAY_EXPLICIT_PATTERN: re.Pattern[str] = re.compile(
    r"\b(UPI[\s/:-]?(?:AUTOPAY|MANDATE))\b",
    re.IGNORECASE,
)

# Bare AUTOPAY token (requires UPI payment channel context)
AUTOPAY_BARE_PATTERN: re.Pattern[str] = re.compile(
    r"\bAUTOPAY\b",
    re.IGNORECASE,
)

# 4. Standing Instruction / SIP: Word boundary with strict trailing delimiter or lookahead
# Matches 'STANDING INSTRUCTION(S)', 'SIP', or 'SI' followed by space/slash/colon/hyphen
SI_PATTERN: re.Pattern[str] = re.compile(
    r"\b(STANDING[\s_-]?INSTRUCTIONS?|SIP|SI(?=[\s/:-]))",
    re.IGNORECASE,
)

# 5. Card e-mandate: Card auto-debits leaking into bank statements
CARD_MANDATE_PATTERN: re.Pattern[str] = re.compile(
    r"\b(CARD[\s/:-]?E?-?MANDATE|E-?MANDATE|CARD[\s/:-]?MANDATE)\b",
    re.IGNORECASE,
)

# Noise tokens common in Indian auto-debit narrations to strip from counterparty candidates
NOISE_WORDS: frozenset[str] = frozenset(
    {
        "PREMIUM",
        "BILL",
        "PAYMENT",
        "PAY",
        "DR",
        "DEBIT",
        "CR",
        "CREDIT",
        "BATCH",
        "TXN",
        "INV",
        "REF",
        "MANDATE",
        "AUTOPAY",
        "SIP",
        "SI",
        "INSTRUCTION",
        "INSTRUCTIONS",
        "FEES",
        "FEE",
        "CHG",
        "CHGS",
        "CHARGES",
        "CORP",
        "COLLECTION",
        "SERVICES",
    }
)


def _normalize(text: str) -> str:
    """Normalize input text: uppercase, remove non-breaking spaces, strip and collapse whitespace."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("\u00a0", " ").replace("\u200b", " ")
    normalized = normalized.upper()
    return re.sub(r"\s+", " ", normalized).strip()


def _extract_umrn(text: str, start_idx: int = 0) -> str | None:
    """Scan for a 20-char (or 18-26 char) alphanumeric UMRN token near the NACH keyword.

    Standard NPCI UMRN format is 20 alphanumeric characters (e.g. NACH0000000000123456).
    However, bank statement narrations may include a 4-character IFSC/bank prefix
    (yielding 24 characters, e.g. HDFC12345678901234567890) or suffer from truncation
    (18-19 characters). This helper scans for tokens of 18 to 26 alphanumeric characters
    containing at least one digit.

    Args:
        text: Normalized bank narration.
        start_idx: Position to begin scanning forward from (typically following NACH keyword).

    Returns:
        Extracted UMRN string if found, otherwise None.
    """
    # Scan forward from start_idx first
    forward_text = text[start_idx:]
    forward_match = re.search(r"\b([A-Z0-9]{18,26})\b", forward_text)
    if forward_match:
        candidate = forward_match.group(1)
        if any(c.isdigit() for c in candidate):
            return candidate

    # Fallback: scan before start_idx if UMRN was placed ahead of the NACH keyword
    if start_idx > 0:
        backward_text = text[:start_idx]
        backward_match = re.search(r"\b([A-Z0-9]{18,26})\b", backward_text)
        if backward_match:
            candidate_pre = backward_match.group(1)
            if any(c.isdigit() for c in candidate_pre):
                return candidate_pre

    return None


def _extract_counterparty(
    text: str,
    keyword_end: int,
    *,
    match_start: int = 0,
    umrn: str | None = None,
) -> str | None:
    """Extract plausible merchant or counterparty name from the narration.

    Strips leading delimiters and punctuation, accounts for UMRN locations,
    stops at digits or long alphanumeric strings, and removes trailing noise words.

    Args:
        text: Normalized bank narration.
        keyword_end: End index of the matched mandate keyword.
        match_start: Start index of the matched mandate keyword (fallback for preceding names).
        umrn: Extracted UMRN if already identified.

    Returns:
        Extracted counterparty name string or None.
    """
    candidate_segment = ""

    # If UMRN was found, check if counterparty sits between keyword and UMRN, or after UMRN
    if umrn and umrn in text:
        umrn_start = text.find(umrn)
        umrn_end = umrn_start + len(umrn)

        if umrn_start > keyword_end:
            between = text[keyword_end:umrn_start].strip()
            letters_in_between = re.sub(r"[^A-Z]", "", between)
            if len(letters_in_between) >= 2:
                candidate_segment = between
            else:
                candidate_segment = text[umrn_end:]
        else:
            candidate_segment = text[keyword_end:]
    else:
        candidate_segment = text[keyword_end:]

    # Fallback: if text after keyword has no alphabetic characters, check text preceding keyword
    if not any(c.isalpha() for c in candidate_segment) and match_start > 0:
        candidate_segment = text[:match_start]

    # Strip leading delimiters (spaces, slashes, colons, hyphens, underscores)
    candidate_segment = re.sub(r"^[\s/:_-]+", "", candidate_segment).strip()

    # If candidate starts with a long UMRN-like token or reference digits, skip it
    candidate_segment = re.sub(r"^[A-Z0-9]{18,26}\b[\s/:_-]*", "", candidate_segment).strip()

    # Extract valid name characters: letters, spaces, ampersands, and dots (stopping at digits/slashes)
    match = re.match(r"^([A-Z&. ]+)", candidate_segment)
    if not match:
        return None

    raw_name = match.group(1).strip()
    words = [w.strip(".:,-") for w in raw_name.split() if w.strip(".:,-")]

    # Strip trailing and leading noise tokens
    while words and words[-1] in NOISE_WORDS:
        words.pop()
    while words and words[0] in NOISE_WORDS:
        words.pop(0)

    if not words:
        return None

    cleaned_name = " ".join(words).strip(" .&/-:")
    if len(re.sub(r"[^A-Z]", "", cleaned_name)) >= 2:
        return cleaned_name

    return None


class MandateDetector:
    """Detects Indian auto-debit and mandate rail keywords in bank transaction narrations.

    Identifies mandates on NACH, ECS, UPI AutoPay, Standing Instructions (SI/SIP),
    and Card e-mandate rails, extracting references (e.g. UMRN, UPI RRN) and counterparties.
    """

    def __init__(self) -> None:
        """Initialize stateless MandateDetector."""
        pass

    def detect(
        self,
        description: str,
        *,
        channel: PaymentChannel | None = None,
    ) -> MandateSignal:
        """Scan transaction narration for mandate keywords and extract structured signals.

        Short-circuit priority:
        NACH > ECS > UPI AutoPay > Standing Instructions > Card e-mandates > UNKNOWN

        Args:
            description: Raw narration or cleaned description string.
            channel: Optional PaymentChannel hint from upstream cleaners. Callers should
                pass this when available, as bank narrations may omit 'UPI' prefix in
                UPI AutoPay debits.

        Returns:
            Frozen MandateSignal with identified rail, confidence, reference, and counterparty.
        """
        normalized = _normalize(description)
        if not normalized:
            return MandateSignal(
                rail=MandateRail.UNKNOWN,
                confidence=0.0,
                matched_keyword=None,
                mandate_reference=None,
                counterparty=None,
                is_recurring_evidence=False,
            )

        # 1. NACH (highest priority, unambiguous mandate evidence)
        nach_match = NACH_PATTERN.search(normalized)
        if nach_match:
            keyword = nach_match.group(0)
            umrn = _extract_umrn(normalized, nach_match.end())
            counterparty = _extract_counterparty(
                normalized,
                nach_match.end(),
                match_start=nach_match.start(),
                umrn=umrn,
            )
            return MandateSignal(
                rail=MandateRail.NACH,
                confidence=0.95,
                matched_keyword=keyword,
                mandate_reference=umrn,
                counterparty=counterparty,
                is_recurring_evidence=True,
            )

        # 2. ECS (legacy electronic clearing service)
        ecs_match = ECS_PATTERN.search(normalized)
        if ecs_match:
            keyword = ecs_match.group(0)
            counterparty = _extract_counterparty(
                normalized,
                ecs_match.end(),
                match_start=ecs_match.start(),
            )
            return MandateSignal(
                rail=MandateRail.ECS,
                confidence=0.90,
                matched_keyword=keyword,
                mandate_reference=None,
                counterparty=counterparty,
                is_recurring_evidence=True,
            )

        # 3. UPI AutoPay
        upi_autopay_match = UPI_AUTOPAY_EXPLICIT_PATTERN.search(normalized)
        is_upi_channel = channel == PaymentChannel.UPI or (
            isinstance(channel, str) and channel.upper() == "UPI"
        )
        bare_autopay_match = AUTOPAY_BARE_PATTERN.search(normalized) if is_upi_channel else None

        matched_upi = upi_autopay_match or bare_autopay_match
        if matched_upi:
            keyword = matched_upi.group(0)
            ref_match = re.search(r"\b(\d{12})\b", normalized)
            mandate_ref = ref_match.group(1) if ref_match else None

            upi_counterparty: str | None = None
            vpa_match = re.search(r"\b([A-Z0-9._-]+@[A-Z]+)\b", normalized)
            if vpa_match:
                vpa_str = vpa_match.group(1)
                prefix = vpa_str.split("@")[0]
                prefix_clean = re.sub(r"[^A-Z]", "", prefix)
                if len(prefix_clean) >= 2:
                    upi_counterparty = prefix
            if not upi_counterparty:
                upi_counterparty = _extract_counterparty(
                    normalized,
                    matched_upi.end(),
                    match_start=matched_upi.start(),
                )

            return MandateSignal(
                rail=MandateRail.UPI_AUTOPAY,
                confidence=0.90,
                matched_keyword=keyword,
                mandate_reference=mandate_ref,
                counterparty=upi_counterparty,
                is_recurring_evidence=True,
            )

        # 4. Standing Instructions / SIP
        si_match = SI_PATTERN.search(normalized)
        if si_match:
            keyword = si_match.group(0).rstrip(" /:-")
            counterparty = _extract_counterparty(
                normalized,
                si_match.end(),
                match_start=si_match.start(),
            )
            return MandateSignal(
                rail=MandateRail.STANDING_INSTRUCTION,
                confidence=0.85,
                matched_keyword=keyword,
                mandate_reference=None,
                counterparty=counterparty,
                is_recurring_evidence=True,
            )

        # 5. Card e-mandate (flag only, card statements out of scope)
        card_match = CARD_MANDATE_PATTERN.search(normalized)
        if card_match:
            keyword = card_match.group(0)
            counterparty = _extract_counterparty(
                normalized,
                card_match.end(),
                match_start=card_match.start(),
            )
            return MandateSignal(
                rail=MandateRail.CARD_EMANDATE,
                confidence=0.80,
                matched_keyword=keyword,
                mandate_reference=None,
                counterparty=counterparty,
                is_recurring_evidence=True,
            )

        # Generic AUTOPAY (weak / ambiguous without UPI channel context):
        # Per design decision, return UNKNOWN rather than polluting the rail enum.
        return MandateSignal(
            rail=MandateRail.UNKNOWN,
            confidence=0.0,
            matched_keyword=None,
            mandate_reference=None,
            counterparty=None,
            is_recurring_evidence=False,
        )
