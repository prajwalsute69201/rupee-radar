"""Deterministic India-specific PII scrubber for DPDP Act 2023 compliance.

Scans raw transaction narrations, cleaned descriptions, and structured payloads,
replacing sensitive Indian financial identifiers with semantic placeholder tokens
before text reaches application logs, LLM prompts (Task 3.5 / Task 6.3), or any
external system.

Design Principles
-----------------
- **Irreversible anonymisation (DPDP Act 2023):** Original PII values are never
  stored, cached, or logged alongside redacted output. Only aggregate counts per
  pattern type are recorded in :class:`ScrubResult` for compliance audit trails.
- **Deterministic regex-only matching:** Uses compiled standard-library regular
  expressions only (zero ML/NER dependencies) for predictable latency and
  auditability across batch statement processing.
- **Context-aware disambiguation:** Numeric patterns prone to false positives on
  amounts or reference numbers (Aadhaar, Indian phone numbers, bank account
  numbers, NACH UMRNs) require a matching context keyword within
  ``context_window_chars`` immediately preceding the match.
- **Specificity-ordered evaluation:** Patterns are ordered most-specific-first
  (e.g. ``AADHAAR`` before ``ACCOUNT_NUMBER``; ``UPI_VPA`` before ``PHONE_IN``
  and ``EMAIL``; ``CARD_NUMBER`` before ``ACCOUNT_NUMBER``). Once a span is
  replaced with a ``[REDACTED_*]`` placeholder, subsequent rules will not match
  its original digits or characters.
- **Idempotent placeholders:** Placeholder tokens such as ``[REDACTED_UPI]`` do
  not match any PII pattern, making repeated scrubbing safe.
- **Stateless & thread-safe:** All regexes are compiled once in
  :meth:`PIIScrubber.__init__`, so a single instance can be shared across threads.

Pipeline Integration Contract
-----------------------------
Upstream:
    Raw narrations from statement parsers (Tasks 1.3-1.5) and cleaned
    descriptions from ``narration_cleaner.py`` (Task 2.3) may retain PII. Scrub
    before:

    1. Emitting any log message containing transaction text (even at ``DEBUG``).
    2. Invoking ``LLMFallbackCategorizer`` (Task 3.5) as defense-in-depth
       alongside its Tier 4 inline redactor.
    3. Invoking ``NarrativeGenerator`` (Task 6.3) as defense-in-depth.

Downstream:
    Only ``scrub_result.text`` leaves the trust boundary; ``scrub_result.redacted_types``
    may be logged for compliance auditing::

        raw_narration = transaction.description
        scrub_result = pii_scrubber.scrub(raw_narration)
        safe_description = scrub_result.text  # only this goes to logs/LLM
        logger.debug(
            "Scrubbed %d PII items: %s",
            scrub_result.redaction_count,
            scrub_result.redacted_types,
        )
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PIIPattern(BaseModel):
    """A single deterministic PII detection rule.

    Attributes:
        name: Unique identifier for the PII category (e.g. ``"UPI_VPA"``).
        pattern: Regular expression string used to locate candidate PII spans.
        placeholder: Irreversible replacement token (e.g. ``"[REDACTED_UPI]"``).
        context_keywords: Optional list of preceding keywords required within
            ``context_window_chars`` before a match for redaction to occur.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    pattern: str
    placeholder: str
    context_keywords: list[str] | None = None


class ScrubResult(BaseModel):
    """Immutable audit result produced by :meth:`PIIScrubber.scrub`.

    Never stores original PII values, preserving irreversible anonymisation
    under India's DPDP Act 2023.
    """

    model_config = ConfigDict(frozen=True)

    text: str
    redaction_count: int
    redacted_types: dict[str, int] = Field(default_factory=dict)
    is_clean: bool


# Ordered by specificity (most specific first) to prevent partial or overlapping
# matches across rules:
# - AADHAAR precedes ACCOUNT_NUMBER so 12-digit Aadhaar strings with Aadhaar
#   context are tagged as [REDACTED_AADHAAR] before the 9-18 digit rule runs.
#   Conservatively, 12-digit numbers without Aadhaar context are NOT redacted as
#   Aadhaar to avoid over-redacting amounts or transaction reference numbers.
# - UPI_VPA precedes PHONE_IN and EMAIL; it uses a negative lookahead for domain
#   TLDs (best-effort disambiguation) so emails such as user@example.com fall
#   through to EMAIL instead of being mislabeled as UPI VPAs.
# - CARD_NUMBER precedes ACCOUNT_NUMBER so 16-digit card numbers are tagged as
#   [REDACTED_CARD].
DEFAULT_PATTERNS: list[PIIPattern] = [
    PIIPattern(
        name="AADHAAR",
        pattern=r"\b\d{4}\s?\d{4}\s?\d{4}\b",
        placeholder="[REDACTED_AADHAAR]",
        context_keywords=["aadhaar", "uid", "aadhar"],
    ),
    PIIPattern(
        name="PAN",
        pattern=r"\b[A-Z]{5}[0-9]{4}[A-Z]\b",
        placeholder="[REDACTED_PAN]",
        context_keywords=None,
    ),
    PIIPattern(
        name="IFSC",
        pattern=r"\b[A-Z]{4}0[A-Z0-9]{6}\b",
        placeholder="[REDACTED_IFSC]",
        context_keywords=None,
    ),
    PIIPattern(
        name="UPI_VPA",
        # Best-effort disambiguation from EMAIL: reject matches whose @-suffix
        # is followed by a dot-separated domain/TLD (e.g. .com, .in, .org, .co.in).
        pattern=(
            r"\b[\w.\-]+@(?![a-zA-Z0-9.\-]*\.[a-zA-Z]{2,}\b)"
            r"[a-zA-Z]{2,}\b(?![.\-]?[a-zA-Z0-9])"
        ),
        placeholder="[REDACTED_UPI]",
        context_keywords=None,
    ),
    PIIPattern(
        name="CARD_NUMBER",
        pattern=r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b",
        placeholder="[REDACTED_CARD]",
        context_keywords=None,
    ),
    PIIPattern(
        name="PHONE_IN",
        # Lookarounds handle +91 prefixes cleanly (where \b before '+' fails)
        # while avoiding partial matches inside longer alphanumeric identifiers.
        pattern=r"(?:(?<!\d)(?=\+91)|(?<!\w))(?:\+91[\-\s]?)?[6-9]\d{9}(?!\w)",
        placeholder="[REDACTED_PHONE]",
        context_keywords=["phone", "mob", "mobile", "call", "contact"],
    ),
    PIIPattern(
        name="ACCOUNT_NUMBER",
        # Requires account context keywords so large transaction amounts are left intact.
        pattern=r"(?i)(?:(?<=a/c)|(?<!\w))\d{9,18}(?!\w)",
        placeholder="[REDACTED_ACCT]",
        context_keywords=["a/c", "acct", "account", "acc no"],
    ),
    PIIPattern(
        name="UMRN",
        pattern=r"\b[A-Z0-9]{20}\b",
        placeholder="[REDACTED_UMRN]",
        context_keywords=["nach", "umrn", "mandate"],
    ),
    PIIPattern(
        name="EMAIL",
        pattern=r"\b[\w.%+\-]+@[\w.\-]+\.[a-zA-Z]{2,}\b",
        placeholder="[REDACTED_EMAIL]",
        context_keywords=None,
    ),
]


@dataclass(frozen=True, slots=True)
class _CompiledRule:
    """Internal pre-compiled representation of a :class:`PIIPattern`."""

    spec: PIIPattern
    pattern: re.Pattern[str]
    keyword_pattern: re.Pattern[str] | None


def _compile_context_keywords(keywords: list[str] | None) -> re.Pattern[str] | None:
    """Compile case-insensitive, word-boundary-aware context keyword regex."""
    if keywords is None:
        return None
    if not keywords:
        # Explicit empty keyword list can never be satisfied.
        return re.compile(r"(?!x)x")

    clauses: list[str] = []
    for kw in keywords:
        escaped = re.sub(r"\\ +", r"\\s+", re.escape(kw.strip()))
        clauses.append(rf"(?<!\w){escaped}(?!\w)")
    return re.compile("|".join(clauses), re.IGNORECASE)


class PIIScrubber:
    """Thread-safe, deterministic PII scrubber for Indian financial text.

    Pre-compiles all detection rules at construction time and replaces matched
    PII spans with irreversible semantic placeholders.
    """

    def __init__(
        self,
        *,
        patterns: list[PIIPattern] | None = None,
        context_window_chars: int = 25,
    ) -> None:
        """Initialize the scrubber and pre-compile all PII rules.

        Args:
            patterns: Ordered list of :class:`PIIPattern` rules. Defaults to
                :data:`DEFAULT_PATTERNS`.
            context_window_chars: Number of characters immediately preceding a
                match to inspect for context keywords.

        Raises:
            ValueError: If ``context_window_chars`` is negative or any pattern
                fails regex compilation (only the pattern name is included in the
                error message).
        """
        if context_window_chars < 0:
            raise ValueError("context_window_chars must be non-negative")

        self._context_window_chars = context_window_chars
        rule_specs = DEFAULT_PATTERNS if patterns is None else patterns

        compiled_rules: list[_CompiledRule] = []
        for spec in rule_specs:
            try:
                compiled_pattern = re.compile(spec.pattern)
            except re.error as exc:
                # Never include spec.pattern in error messages to avoid leaking
                # sensitive-looking rule strings into logs.
                raise ValueError(f"Invalid regex pattern for PII rule '{spec.name}'") from exc

            keyword_pattern = _compile_context_keywords(spec.context_keywords)
            compiled_rules.append(
                _CompiledRule(
                    spec=spec,
                    pattern=compiled_pattern,
                    keyword_pattern=keyword_pattern,
                )
            )

        self._rules: tuple[_CompiledRule, ...] = tuple(compiled_rules)

    @property
    def context_window_chars(self) -> int:
        """Return the configured preceding context window size in characters."""
        return self._context_window_chars

    def scrub(self, text: str) -> ScrubResult:
        """Scrub PII from a single text string.

        Args:
            text: Raw narration, description, or free-text string.

        Returns:
            :class:`ScrubResult` with redacted text and per-type replacement counts.
        """
        if not text:
            return ScrubResult(
                text=text,
                redaction_count=0,
                redacted_types={},
                is_clean=True,
            )

        current_text = text
        redacted_types: dict[str, int] = {}
        total_count = 0

        for rule in self._rules:
            if rule.keyword_pattern is None:
                current_text, count = rule.pattern.subn(rule.spec.placeholder, current_text)
            else:
                current_text, count = self._apply_context_rule(rule, current_text)

            if count > 0:
                redacted_types[rule.spec.name] = redacted_types.get(rule.spec.name, 0) + count
                total_count += count

        return ScrubResult(
            text=current_text,
            redaction_count=total_count,
            redacted_types=redacted_types,
            is_clean=total_count == 0,
        )

    def _apply_context_rule(self, rule: _CompiledRule, text: str) -> tuple[str, int]:
        """Apply a context-aware pattern, replacing only matches with nearby keywords."""
        keyword_pattern = rule.keyword_pattern
        if keyword_pattern is None:  # pragma: no cover - defensive guard
            return rule.pattern.subn(rule.spec.placeholder, text)

        match_count = 0
        window_size = self._context_window_chars
        placeholder = rule.spec.placeholder

        def _replace(match: re.Match[str]) -> str:
            nonlocal match_count
            start = match.start()
            window_start = max(0, start - window_size)
            preceding_window = text[window_start:start]
            if keyword_pattern.search(preceding_window) is not None:
                match_count += 1
                return placeholder
            return match.group(0)

        scrubbed = rule.pattern.sub(_replace, text)
        return scrubbed, match_count

    def scrub_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        """Recursively scrub all string values in a nested dict/list structure.

        Dictionary keys are never scrubbed; ``None`` and non-string scalar values
        are passed through unchanged.

        Args:
            data: Structured dictionary (e.g. a logging payload).

        Returns:
            A new dictionary with all nested string values scrubbed.
        """
        return {key: self._scrub_value(value) for key, value in data.items()}

    def _scrub_value(self, value: Any) -> Any:
        """Recursively scrub strings inside dicts, lists, and tuples."""
        if isinstance(value, str):
            return self.scrub(value).text
        if isinstance(value, dict):
            return {k: self._scrub_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._scrub_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self._scrub_value(item) for item in value)
        return value
