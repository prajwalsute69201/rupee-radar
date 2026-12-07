"""Deterministic numeric guardrail auditor for financial insight narratives.

Verifies every numeric claim in the LLM-generated narrative against the FactManifest.
Catches hallucinated numbers, misattributions, and erroneous calculations before
insights reach the user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.cleaners.currency import parse_inr
from src.insights.fact_extractor import FactManifest
from src.models.transaction import TransactionCategory

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class NumericClaim(BaseModel):
    """A single numeric claim extracted from the narrative."""

    model_config = ConfigDict(frozen=True)

    raw_text: str = Field(description="Raw text of the extracted claim (e.g. ₹18,000, 36%, 1.8L)")
    value: Decimal = Field(
        description="Normalized canonical numeric value (e.g. 18000, 36, 180000)"
    )
    unit: str | None = Field(
        default=None, description="Claim unit: 'currency', 'percent', 'multiplier', 'count', None"
    )
    context: str = Field(
        description="The token window around the claim for attribution and arithmetic signals"
    )
    position: int = Field(description="Character start offset in the narrative")


class VerificationResult(BaseModel):
    """Deterministic outcome of the numeric guardrail verification."""

    model_config = ConfigDict(frozen=True)

    is_valid: bool = Field(description="True if zero claims are ungrounded or misattributed")
    total_claims: int = Field(ge=0, description="Total number of numeric claims identified")
    grounded_claims: int = Field(ge=0, description="Number of claims verified against the manifest")
    ungrounded_claims: int = Field(ge=0, description="Number of claims failing verification")
    ungrounded_details: list[NumericClaim] = Field(
        default_factory=list, description="List of ungrounded or misattributed claims"
    )
    score: float = Field(
        ge=0.0, le=1.0, description="Ratio of grounded claims to total claims (1.0 if empty)"
    )
    failure_reason: str | None = Field(
        default=None, description="Reason for failure: 'ungrounded_numbers', 'misattribution', etc."
    )


# ---------------------------------------------------------------------------
# Constants & Exclusion Patterns
# ---------------------------------------------------------------------------

NUMBER_WORDS: dict[str, int] = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
}

DATE_PATTERNS: list[re.Pattern[str]] = [
    # Month + day: "January 15", "Jan 15", "Jan 15th"
    re.compile(
        r"(?i)\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+\d{1,2}(?:st|nd|rd|th)?\b"
    ),
    # Day + month: "15 January", "15th Jan", "15 of February"
    re.compile(
        r"(?i)\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
    ),
    # Date formats: "15/01/2024", "2024-01-15", "15-01-2024"
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"),
    re.compile(r"\b\d{4}[/-]\d{1,2}[/-]\d{1,2}\b"),
    # Isolated 4-digit years: 2020 to 2035
    re.compile(r"\b20[2-3]\d\b"),
]

LIST_MARKER_PATTERN: re.Pattern[str] = re.compile(r"(?:^|(?<=\n))\s*\d+\.\s+")
VERSION_PATTERN: re.Pattern[str] = re.compile(r"(?i)\bv\d+(?:\.\d+)*\b|\b\d+\.\d+\.\d+\b")
ORDINAL_PATTERN: re.Pattern[str] = re.compile(r"\b\d+(?:st|nd|rd|th)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ManifestEntry:
    """An audited numeric field from the FactManifest."""

    path: str
    value: Decimal
    subject: str | None
    unit_type: str | None


# ---------------------------------------------------------------------------
# Verifier Class
# ---------------------------------------------------------------------------


class NumericVerifier:
    """Deterministic, derivation-aware numeric claim auditor for financial insights."""

    def __init__(
        self,
        *,
        rounding_tolerance: float = 0.01,
        allow_derived: bool = True,
        max_derivation_depth: int = 2,
    ) -> None:
        """Initialize the NumericVerifier.

        Args:
            rounding_tolerance: Relative tolerance threshold for rounded values (default 0.01 = 1%).
            allow_derived: Whether arithmetic derivations (ratios, averages, sums) are allowed.
            max_derivation_depth: Maximum combination depth for derivations (default 2).
        """
        self.rounding_tolerance = rounding_tolerance
        self.allow_derived = allow_derived
        self.max_derivation_depth = max_derivation_depth

    def verify(self, narrative: str, manifest: FactManifest) -> VerificationResult:
        """Verify all numeric claims in the narrative against the FactManifest.

        Returns:
            VerificationResult detailing grounded vs ungrounded claims and validity.
        """
        if not narrative or not narrative.strip():
            return VerificationResult(
                is_valid=True,
                total_claims=0,
                grounded_claims=0,
                ungrounded_claims=0,
                ungrounded_details=[],
                score=1.0,
                failure_reason=None,
            )

        claims = self._extract_claims(narrative, manifest)
        if not claims:
            return VerificationResult(
                is_valid=True,
                total_claims=0,
                grounded_claims=0,
                ungrounded_claims=0,
                ungrounded_details=[],
                score=1.0,
                failure_reason=None,
            )

        entries = self._extract_manifest_entries(manifest)
        ungrounded: list[NumericClaim] = []
        has_misattribution = False

        for claim in claims:
            is_grounded, is_misattr = self._ground_claim(claim, entries, manifest)
            if not is_grounded:
                ungrounded.append(claim)
                if is_misattr:
                    has_misattribution = True

        total_claims = len(claims)
        ungrounded_claims = len(ungrounded)
        grounded_claims = total_claims - ungrounded_claims
        score = float(grounded_claims) / float(total_claims) if total_claims > 0 else 1.0
        is_valid = ungrounded_claims == 0

        failure_reason: str | None = None
        if not is_valid:
            failure_reason = "misattribution" if has_misattribution else "ungrounded_numbers"

        return VerificationResult(
            is_valid=is_valid,
            total_claims=total_claims,
            grounded_claims=grounded_claims,
            ungrounded_claims=ungrounded_claims,
            ungrounded_details=ungrounded,
            score=score,
            failure_reason=failure_reason,
        )

    def extract_claims(self, text: str, manifest: FactManifest | None = None) -> list[NumericClaim]:
        """Public wrapper around _extract_claims for testing and diagnostics."""
        return self._extract_claims(text, manifest)

    # -----------------------------------------------------------------------
    # Internal Extraction Logic
    # -----------------------------------------------------------------------

    def _extract_claims(
        self, text: str, manifest: FactManifest | None = None
    ) -> list[NumericClaim]:
        """Extract all numeric claims from text while honoring exclusion rules."""
        exclusion_spans: list[tuple[int, int]] = []

        # 1. Dates
        for pat in DATE_PATTERNS:
            for m in pat.finditer(text):
                exclusion_spans.append(m.span())

        # 2. List markers, version numbers, and ordinals
        for pat in (LIST_MARKER_PATTERN, VERSION_PATTERN, ORDINAL_PATTERN):
            for m in pat.finditer(text):
                exclusion_spans.append(m.span())

        # 3. Known merchant names containing digits (e.g. 7-Eleven)
        known_merchants: list[str] = []
        if manifest is not None:
            known_merchants.extend(
                m.merchant for m in manifest.top_merchants if any(c.isdigit() for c in m.merchant)
            )

        # Also generic hyphenated brand names with digits like "7-Eleven"
        generic_brand_pat = re.compile(r"\b\d+-[a-zA-Z0-9_-]+\b")
        for m in generic_brand_pat.finditer(text):
            exclusion_spans.append(m.span())

        for merch in known_merchants:
            pattern = re.compile(re.escape(merch), re.IGNORECASE)
            for m in pattern.finditer(text):
                exclusion_spans.append(m.span())

        def is_excluded(start: int, end: int) -> bool:
            return any(not (end <= xs or start >= xe) for xs, xe in exclusion_spans)

        claims: list[NumericClaim] = []
        occupied_spans: list[tuple[int, int]] = []

        def span_overlaps(start: int, end: int) -> bool:
            return any(not (end <= os or start >= oe) for os, oe in occupied_spans)

        # 4. Currency claims (symbols, prefixes, suffixes, lakh/crore)
        # Matches: ₹1,23,456.78, ₹18,000, Rs. 18,000, INR 18000, ₹1.8L, ₹2.5Cr, ₹-5,000
        curr_pat = re.compile(
            r"(?i)(?:[-+]?\s*(?:₹|Rs\.?|INR|Rupees?)\s*[-+]?[\d,]+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr|thousands?|k|l)?\b|[-+]?[\d,]+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr)\b)"
        )
        for m in curr_pat.finditer(text):
            s, e = m.span()
            if is_excluded(s, e) or span_overlaps(s, e):
                continue
            raw = m.group(0).strip()
            try:
                val = parse_inr(raw)
                ctx = self._extract_context(text, s, e)
                claims.append(
                    NumericClaim(raw_text=raw, value=val, unit="currency", context=ctx, position=s)
                )
                occupied_spans.append((s, e))
            except Exception:
                continue

        # 5. Percentage claims (36%, 36.5%, 40 percent)
        pct_pat = re.compile(r"([-+]?[\d,]+(?:\.\d+)?)\s*(?:%|percent\b)")
        for m in pct_pat.finditer(text):
            s, e = m.span()
            if is_excluded(s, e) or span_overlaps(s, e):
                continue
            raw = m.group(0).strip()
            val = Decimal(m.group(1).replace(",", ""))
            ctx = self._extract_context(text, s, e)
            claims.append(
                NumericClaim(raw_text=raw, value=val, unit="percent", context=ctx, position=s)
            )
            occupied_spans.append((s, e))

        # 6. Multiplier claims (10x, 3x)
        mult_pat = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[xX]\b|\u00d7)")
        for m in mult_pat.finditer(text):
            s, e = m.span()
            if is_excluded(s, e) or span_overlaps(s, e):
                continue
            raw = m.group(0).strip()
            val = Decimal(m.group(1).replace(",", ""))
            ctx = self._extract_context(text, s, e)
            claims.append(
                NumericClaim(raw_text=raw, value=val, unit="multiplier", context=ctx, position=s)
            )
            occupied_spans.append((s, e))

        # 7. Count claims with explicit units (12 transactions, 3 merchants)
        count_pat = re.compile(
            r"\b(\d+)\s+(transactions?|orders?|merchants?|subscriptions?|categories?|purchases?|items?|bills?|charges?|months?|days?)\b",
            re.IGNORECASE,
        )
        for m in count_pat.finditer(text):
            s, e = m.span()
            if is_excluded(s, e) or span_overlaps(s, e):
                continue
            num_val = int(m.group(1))
            if num_val <= 1:
                # Exclude 0 and 1 for counts as prose noise
                continue
            raw = m.group(0).strip()
            val = Decimal(num_val)
            ctx = self._extract_context(text, s, e)
            claims.append(
                NumericClaim(raw_text=raw, value=val, unit="count", context=ctx, position=s)
            )
            occupied_spans.append((s, e))

        # 8. Number words ("twelve", "three")
        word_pat = re.compile(
            r"(?i)\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty)\b"
        )
        for m in word_pat.finditer(text):
            s, e = m.span()
            if is_excluded(s, e) or span_overlaps(s, e):
                continue
            word = m.group(1).lower()
            if word in NUMBER_WORDS:
                num_val = NUMBER_WORDS[word]
                if num_val <= 1:
                    continue
                raw = m.group(0).strip()
                val = Decimal(num_val)
                ctx = self._extract_context(text, s, e)
                claims.append(
                    NumericClaim(raw_text=raw, value=val, unit="count", context=ctx, position=s)
                )
                occupied_spans.append((s, e))

        claims.sort(key=lambda c: c.position)
        return claims

    def _extract_context(self, text: str, start: int, end: int, window: int = 40) -> str:
        """Extract a normalized window around the claim position."""
        ctx_start = max(0, start - window)
        ctx_end = min(len(text), end + window)
        return text[ctx_start:ctx_end].strip()

    # -----------------------------------------------------------------------
    # Manifest Grounding Logic
    # -----------------------------------------------------------------------

    def _extract_manifest_entries(self, manifest: FactManifest) -> list[ManifestEntry]:
        """Flatten FactManifest into a list of structured numeric entries."""
        entries: list[ManifestEntry] = [
            ManifestEntry("total_income", manifest.total_income, None, "currency"),
            ManifestEntry("total_expenses", manifest.total_expenses, None, "currency"),
            ManifestEntry("net_cashflow", manifest.net_cashflow, None, "currency"),
            ManifestEntry("avg_monthly_expenses", manifest.avg_monthly_expenses, None, "currency"),
            ManifestEntry("avg_monthly_income", manifest.avg_monthly_income, None, "currency"),
            ManifestEntry(
                "recurring_annualized_total", manifest.recurring_annualized_total, None, "currency"
            ),
            ManifestEntry(
                "recurring_share_of_expenses",
                Decimal(str(round(manifest.recurring_share_of_expenses, 2))),
                None,
                "percent",
            ),
            ManifestEntry(
                "unknown_merchant_percentage",
                Decimal(str(round(manifest.unknown_merchant_percentage, 2))),
                None,
                "percent",
            ),
            ManifestEntry(
                "merchant_hhi", Decimal(str(round(manifest.merchant_hhi, 2))), None, None
            ),
            ManifestEntry("months_covered", Decimal(manifest.months_covered), None, "count"),
            ManifestEntry("recurring_count", Decimal(manifest.recurring_count), None, "count"),
        ]

        # Top categories
        for idx, cat in enumerate(manifest.top_categories):
            subject = cat.category.value
            entries.extend(
                [
                    ManifestEntry(
                        f"top_categories[{idx}].total_amount", cat.total_amount, subject, "currency"
                    ),
                    ManifestEntry(
                        f"top_categories[{idx}].percentage_of_total",
                        Decimal(str(round(cat.percentage_of_total, 2))),
                        subject,
                        "percent",
                    ),
                    ManifestEntry(
                        f"top_categories[{idx}].transaction_count",
                        Decimal(cat.transaction_count),
                        subject,
                        "count",
                    ),
                    ManifestEntry(
                        f"top_categories[{idx}].merchant_count",
                        Decimal(cat.merchant_count),
                        subject,
                        "count",
                    ),
                ]
            )

        # Top merchants
        for idx, merch in enumerate(manifest.top_merchants):
            subject = merch.merchant
            entries.extend(
                [
                    ManifestEntry(
                        f"top_merchants[{idx}].total_amount",
                        merch.total_amount,
                        subject,
                        "currency",
                    ),
                    ManifestEntry(
                        f"top_merchants[{idx}].percentage_of_total",
                        Decimal(str(round(merch.percentage_of_total, 2))),
                        subject,
                        "percent",
                    ),
                    ManifestEntry(
                        f"top_merchants[{idx}].transaction_count",
                        Decimal(merch.transaction_count),
                        subject,
                        "count",
                    ),
                ]
            )

        # MoM movers
        for idx, mover in enumerate(manifest.mom_movers):
            subject = mover.category.value
            entries.extend(
                [
                    ManifestEntry(
                        f"mom_movers[{idx}].current_month_total",
                        mover.current_month_total,
                        subject,
                        "currency",
                    ),
                    ManifestEntry(
                        f"mom_movers[{idx}].previous_month_total",
                        mover.previous_month_total,
                        subject,
                        "currency",
                    ),
                    ManifestEntry(
                        f"mom_movers[{idx}].absolute_change",
                        mover.absolute_change,
                        subject,
                        "currency",
                    ),
                ]
            )
            if mover.percentage_change is not None:
                entries.append(
                    ManifestEntry(
                        f"mom_movers[{idx}].percentage_change",
                        Decimal(str(round(mover.percentage_change, 2))),
                        subject,
                        "percent",
                    )
                )

        # Distribution stats
        dist = manifest.distribution
        entries.extend(
            [
                ManifestEntry("distribution.count", Decimal(dist.count), None, "count"),
                ManifestEntry("distribution.mean", dist.mean, None, "currency"),
                ManifestEntry("distribution.median", dist.median, None, "currency"),
                ManifestEntry("distribution.std", dist.std, None, "currency"),
                ManifestEntry("distribution.p50", dist.p50, None, "currency"),
                ManifestEntry("distribution.p90", dist.p90, None, "currency"),
                ManifestEntry("distribution.p95", dist.p95, None, "currency"),
                ManifestEntry("distribution.p99", dist.p99, None, "currency"),
                ManifestEntry("distribution.min", dist.min, None, "currency"),
                ManifestEntry("distribution.max", dist.max, None, "currency"),
                ManifestEntry("distribution.total", dist.total, None, "currency"),
            ]
        )

        return entries

    def _ground_claim(
        self,
        claim: NumericClaim,
        entries: list[ManifestEntry],
        manifest: FactManifest,
    ) -> tuple[bool, bool]:
        """Attempt to ground a claim against manifest entries.

        Returns:
            (is_grounded, is_misattributed)
        """
        claim_subject = self._detect_subject(claim.context, manifest)

        # 1. Direct match check
        direct_matches: list[ManifestEntry] = []
        for entry in entries:
            if not self._is_unit_compatible(claim.unit, entry.unit_type):
                continue

            diff = abs(claim.value - entry.value)
            # Accommodate negative/absolute conventions for expenses
            if diff > Decimal("0") and claim.unit == "currency":
                diff = min(diff, abs(abs(claim.value) - abs(entry.value)))

            denom = max(abs(entry.value), Decimal("1"))
            rel_diff = float(diff / denom)

            if rel_diff <= self.rounding_tolerance:
                direct_matches.append(entry)

        if direct_matches:
            # Check for misattribution across direct matches
            if claim_subject is not None:
                has_subject_match = any(
                    e.subject is None or e.subject.upper() == claim_subject.upper()
                    for e in direct_matches
                )
                if not has_subject_match:
                    # Claim matched a value belonging to a different subject
                    return False, True
            return True, False

        # 2. Derived match check
        if self.allow_derived and self._has_arithmetic_signal(claim):
            if self._ground_derived_claim(claim, entries, manifest, claim_subject):
                return True, False

        return False, False

    def _is_unit_compatible(self, claim_unit: str | None, entry_unit: str | None) -> bool:
        """Check if claim unit matches manifest entry unit."""
        if claim_unit is None or entry_unit is None:
            return True
        return claim_unit == entry_unit

    def _detect_subject(self, context: str, manifest: FactManifest) -> str | None:
        """Detect category or merchant subject mentioned in context."""
        ctx_upper = context.upper()

        # Check known categories
        for cat in TransactionCategory:
            if re.search(rf"\b{cat.value}\b", ctx_upper):
                return cat.value

        # Check known merchants
        for merch in manifest.top_merchants:
            if re.search(rf"\b{re.escape(merch.merchant.upper())}\b", ctx_upper):
                return merch.merchant

        # Heuristic: nearest capitalized word
        words: list[str] = [
            str(w)
            for w in re.findall(r"\b[A-Za-z_-]+\b", context)
            if w.isupper()
            and w.upper()
            not in {
                "YOU",
                "YOUR",
                "WE",
                "THE",
                "THIS",
                "A",
                "AN",
                "IN",
                "ON",
                "AT",
                "TO",
                "OF",
                "WITH",
                "RS",
                "INR",
            }
        ]
        if words:
            return words[-1]

        return None

    def _has_arithmetic_signal(self, claim: NumericClaim) -> bool:
        """Check if claim context contains arithmetic indicator words."""
        ctx = claim.context.lower()
        signals = [
            "average",
            "mean",
            "total",
            "combined",
            "sum",
            "together",
            "grew by",
            "increased by",
            "decreased by",
            "gap",
            "difference",
            "more than",
            "less than",
            "doubled",
            "halved",
            "triple",
            "times",
            "percent",
            "%",
            "of spending",
            "share",
            "proportion",
        ]
        return any(sig in ctx for sig in signals) or claim.unit in ("percent", "multiplier")

    def _ground_derived_claim(
        self,
        claim: NumericClaim,
        entries: list[ManifestEntry],
        manifest: FactManifest,
        claim_subject: str | None,
    ) -> bool:
        """Attempt to ground claim through simple arithmetic combinations."""
        ctx = claim.context.lower()

        # Ratio / Percentage derivation: (A / B) * 100
        if (
            claim.unit == "percent"
            or "%" in ctx
            or "percent" in ctx
            or "of" in ctx
            or "share" in ctx
        ):
            for a in entries:
                if a.unit_type != "currency":
                    continue
                for b in entries:
                    if b.unit_type != "currency" or b.value <= Decimal("0"):
                        continue
                    derived_pct = (a.value / b.value) * Decimal("100")
                    denom = max(abs(claim.value), Decimal("1"))
                    if float(abs(derived_pct - claim.value) / denom) <= self.rounding_tolerance:
                        if (
                            claim_subject is None
                            or a.subject is None
                            or a.subject.upper() == claim_subject.upper()
                        ):
                            return True

        # Average derivation
        if "average" in ctx or "mean" in ctx or "per month" in ctx:
            # Check avg monthly expenses/income
            if (
                float(
                    abs(manifest.avg_monthly_expenses - claim.value)
                    / max(manifest.avg_monthly_expenses, Decimal("1"))
                )
                <= self.rounding_tolerance
            ):
                return True
            if (
                float(
                    abs(manifest.avg_monthly_income - claim.value)
                    / max(manifest.avg_monthly_income, Decimal("1"))
                )
                <= self.rounding_tolerance
            ):
                return True
            if (
                float(
                    abs(manifest.distribution.mean - claim.value)
                    / max(manifest.distribution.mean, Decimal("1"))
                )
                <= self.rounding_tolerance
            ):
                return True

            # Average across monthly mover figures if available
            mover_totals = [m.current_month_total for m in manifest.mom_movers]
            if len(mover_totals) > 1:
                avg_movers = sum(mover_totals) / Decimal(len(mover_totals))
                if (
                    float(abs(avg_movers - claim.value) / max(avg_movers, Decimal("1")))
                    <= self.rounding_tolerance
                ):
                    return True

        # Multiplier derivation: A / B
        if (
            claim.unit == "multiplier"
            or "times" in ctx
            or "x" in ctx
            or "\u00d7" in ctx
            or "doubled" in ctx
        ):
            for a in entries:
                for b in entries:
                    if b.value <= Decimal("0"):
                        continue
                    mult = a.value / b.value
                    denom = max(abs(claim.value), Decimal("1"))
                    if float(abs(mult - claim.value) / denom) <= self.rounding_tolerance:
                        return True

        # Sum derivation: A + B
        if "total" in ctx or "combined" in ctx or "sum" in ctx or "together" in ctx:
            for i, a in enumerate(entries):
                for b in entries[i + 1 :]:
                    if a.unit_type != b.unit_type:
                        continue
                    derived_sum = a.value + b.value
                    denom = max(abs(claim.value), Decimal("1"))
                    if float(abs(derived_sum - claim.value) / denom) <= self.rounding_tolerance:
                        return True

        # Difference derivation: A - B
        if "grew by" in ctx or "increased by" in ctx or "difference" in ctx or "gap" in ctx:
            for a in entries:
                for b in entries:
                    if a.unit_type != b.unit_type or a == b:
                        continue
                    diff = abs(a.value - b.value)
                    denom = max(abs(claim.value), Decimal("1"))
                    if float(abs(diff - claim.value) / denom) <= self.rounding_tolerance:
                        return True

        return False
