"""Local deterministic PII detection and redaction layer.

This module sanitizes raw Indian bank transaction narrations before transmission to
external LLM APIs (Tier 4), ensuring full compliance with DPDP Act 2023 and RBI data
localisation guidelines.

Sensitive data detected and redacted:
- NEFT / RTGS Unique Transaction References (UTRs)
- UPI Virtual Payment Addresses (VPAs)
- Indian mobile phone numbers (with preceding context or +91 prefixes)
- Bank account numbers (preceded by A/C, ACCT, ACCOUNT context)
- Credit / debit card numbers (16-digit spaced/dashed formats)
- Bank IFSC codes
- Email addresses
- Generic reconciliation reference numbers (12+ digit strings)
"""

from __future__ import annotations

import re

# ==============================================================================
# Compiled Regular Expressions for PII Detection
# Ordered by specificity to prevent generic patterns from stealing contextual PII
# ==============================================================================

# 1. NEFT / RTGS UTR: RBI 22-char or 16-digit alphanumeric UTR, often preceded by NEFT/RTGS CR/DR
_UTR_RE: re.Pattern[str] = re.compile(
    r"(?i)(?:(?:NEFT|RTGS)(?:\s+(?:CR|DR))?[:\s/-]*)?[A-Z]{4}\d{10,18}\b"
)

# 2. UPI VPA: e.g. user@okaxis, merchant@ybl
_VPA_RE: re.Pattern[str] = re.compile(r"\b[a-zA-Z0-9._-]+@[a-zA-Z]+\b")

# 3. Credit / Debit card number: 16 digits formatted with spaces or hyphens
_CARD_RE: re.Pattern[str] = re.compile(r"\b(?:\d{4}[\s-]?){3}\d{4}\b")

# 4. Bank Account Number: 9 to 18 digits preceded by account markers (A/C, ACCT, ACCOUNT)
_ACCOUNT_RE: re.Pattern[str] = re.compile(r"(?i)\b(A/C|ACCT|ACCOUNT)([\s#.:-]+)(\d{9,18})\b")

# 5. Mobile / Phone Number: 10 digits preceded by phone markers or prefixed with +91
_PHONE_RE: re.Pattern[str] = re.compile(
    r"(?i)(?:\b(PHONE|MOB|PH|MOBILE|TEL)([\s#.:-]+)(\d{10})\b|(\+?91[-\s]?[6-9]\d{9})\b)"
)

# 6. IFSC Code: 4 alphabetic characters + 0 + 6 alphanumeric characters
_IFSC_RE: re.Pattern[str] = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")

# 7. Email Address: standard email format (with TLD domain suffix)
_EMAIL_RE: re.Pattern[str] = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")

# 8. Generic Reference Number: 12 or more consecutive digits (e.g. UPI RRN, IMPS ref)
_REF_RE: re.Pattern[str] = re.compile(r"\b\d{12,}\b")


def redact_pii(text: str) -> tuple[str, dict[str, str]]:
    """Sanitize raw financial narration text by replacing PII with semantic placeholders.

    Evaluation is strictly local, deterministic, and fast (regex only, zero network).
    The returned `redaction_map` maps placeholder names (e.g. `[VPA]`, `[UTR]`) to their
    original values for local debugging/audit trails; this map must NEVER be transmitted
    to external APIs.

    Args:
        text: Raw statement narration or counterparty string.

    Returns:
        A tuple of (sanitized_text, redaction_map).
    """
    if not text:
        return text, {}

    sanitized = text
    redaction_map: dict[str, str] = {}

    def _record_redaction(base_placeholder: str, original_val: str) -> str:
        tag_name = base_placeholder.strip("[]")
        if base_placeholder not in redaction_map:
            key = base_placeholder
        else:
            # Generate sequential key for local audit map if same placeholder repeats
            count = sum(1 for k in redaction_map if k.startswith(f"[{tag_name}"))
            key = f"[{tag_name}_{count + 1}]"
        redaction_map[key] = original_val
        return base_placeholder

    # 1. UTR (NEFT / RTGS)
    def _rep_utr(m: re.Match[str]) -> str:
        return _record_redaction("[UTR]", m.group(0))

    sanitized = _UTR_RE.sub(_rep_utr, sanitized)

    # 2. UPI VPA
    def _rep_vpa(m: re.Match[str]) -> str:
        return _record_redaction("[VPA]", m.group(0))

    sanitized = _VPA_RE.sub(_rep_vpa, sanitized)

    # 3. Card Number
    def _rep_card(m: re.Match[str]) -> str:
        return _record_redaction("[CARD]", m.group(0))

    sanitized = _CARD_RE.sub(_rep_card, sanitized)

    # 4. Bank Account Number (context-aware: preceded by A/C, ACCT, ACCOUNT)
    def _rep_account(m: re.Match[str]) -> str:
        prefix = m.group(1)
        sep = m.group(2)
        account_num = m.group(3)
        placeholder = _record_redaction("[ACCOUNT]", account_num)
        return f"{prefix}{sep}{placeholder}"

    sanitized = _ACCOUNT_RE.sub(_rep_account, sanitized)

    # 5. Phone Number (context-aware: preceded by PHONE/MOB or +91 prefix)
    def _rep_phone(m: re.Match[str]) -> str:
        if m.group(1):  # Preceded by phone keyword
            prefix = m.group(1)
            sep = m.group(2)
            phone_num = m.group(3)
            placeholder = _record_redaction("[PHONE]", phone_num)
            return f"{prefix}{sep}{placeholder}"
        # +91 prefix
        phone_num = m.group(4)
        return _record_redaction("[PHONE]", phone_num)

    sanitized = _PHONE_RE.sub(_rep_phone, sanitized)

    # 6. IFSC Code
    def _rep_ifsc(m: re.Match[str]) -> str:
        return _record_redaction("[IFSC]", m.group(0))

    sanitized = _IFSC_RE.sub(_rep_ifsc, sanitized)

    # 7. Email Address
    def _rep_email(m: re.Match[str]) -> str:
        return _record_redaction("[EMAIL]", m.group(0))

    sanitized = _EMAIL_RE.sub(_rep_email, sanitized)

    # 8. Generic Reference Numbers (12+ digits)
    def _rep_ref(m: re.Match[str]) -> str:
        return _record_redaction("[REF]", m.group(0))

    sanitized = _REF_RE.sub(_rep_ref, sanitized)

    return sanitized, redaction_map
