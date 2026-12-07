"""Refund and reversal offsetting layer.

This module identifies refund and reversal transactions, matches them to their original
purchases, and adjusts effective spending so that refunded purchases do not inflate
spending totals or category breakdowns.

The Problem:
When a user buys something for ₹5,000 and returns it for a ₹5,000 refund, the original
purchase is recorded as a ₹5,000 expense. If the refund is naively categorized as income,
spending totals remain inflated by ₹5,000. The correct accounting treatment is to offset
the refund against the original purchase, reducing effective net spending to zero.
Similarly, bank reversals (failed transactions, bank error corrections) must cancel the
original debit entry entirely.

Indian Banking Signals:
- Refunds: Appear as REFUND, RFD, RETURN, or RBI purpose code P1502 (non-import refunds).
- Reversals: Bank-side error corrections or failed UPI debits, containing REV, REVERSAL,
  FAILED, CANCELLED, or REVERSED tokens. Reversals carry higher deterministic confidence
  than merchant-initiated refunds.

Integration Contract (Downstream Analytics Pipeline):
    ```python
    # 1. transfer_filter.filter_and_clean(transactions)       # Task 5.1
    # 2. matches = refund_offsetter.offset(clean_transactions) # Task 5.2 (this task)
    # 3. clean_transactions = refund_offsetter.apply_offsets(clean_transactions, matches)
    # 4. recurring_detector / cadence_clusterer / projections  # Tasks 4.1-4.4
    # 5. spending aggregation / insights generation
    ```
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.models.transaction import Transaction

DEFAULT_REFUND_KEYWORDS: list[str] = [
    "REFUND",
    "RFD",
    "RETURN",
    "P1502",
    "REVERSAL",
]

DEFAULT_REVERSAL_KEYWORDS: list[str] = [
    "REVERSAL",
    "REV",
    "FAILED",
    "CANCELLED",
    "REVERSED",
]

# Standard stopwords excluded during token-overlap description similarity calculation
STOPWORDS: set[str] = {
    "A",
    "AN",
    "THE",
    "AND",
    "OR",
    "FOR",
    "TO",
    "FROM",
    "IN",
    "ON",
    "AT",
    "BY",
    "WITH",
    "OF",
    "REFUND",
    "REVERSAL",
    "REV",
    "RFD",
    "RETURN",
    "FAILED",
    "CANCELLED",
    "REVERSED",
    "P1502",
    "UPI",
    "POS",
    "IMPS",
    "NEFT",
    "RTGS",
    "DR",
    "CR",
    "TXN",
}


class RefundType(StrEnum):
    """Classification of refund and reversal transactions."""

    REFUND = "REFUND"
    REVERSAL = "REVERSAL"
    NOT_REFUND = "NOT_REFUND"


class RefundMatch(BaseModel):
    """Evaluation result for an individual refund or reversal transaction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    refund_id: str = Field(description="Unique identifier of the refund/reversal transaction")
    refund_type: RefundType = Field(description="Identified refund or reversal classification")
    matched_purchase_id: str | None = Field(
        default=None,
        description="Transaction ID of the matched original purchase",
    )
    offset_amount: Decimal = Field(
        description="Amount to subtract from spending totals (positive Decimal)"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Matching confidence score between 0.0 and 1.0",
    )
    should_offset: bool = Field(
        description="True if this refund should offset a purchase in spending totals"
    )

    @property
    def is_offset(self) -> bool:
        """Return True if this refund is actively offset against an original purchase."""
        return self.should_offset and self.matched_purchase_id is not None


def _matches_any_keyword(desc: str, keywords: list[str]) -> bool:
    """Check if description contains any of the specified keywords as distinct tokens."""
    desc_upper = desc.upper()
    for kw in keywords:
        pattern = rf"(?<![A-Z0-9]){re.escape(kw)}(?![A-Z0-9])"
        if re.search(pattern, desc_upper):
            return True
    return False


def _is_merchant_match(p: Transaction, r: Transaction) -> bool:
    """Best-effort check if purchase and refund share the same merchant."""
    p_merch = p.merchant.strip().upper() if p.merchant else None
    r_merch = r.merchant.strip().upper() if r.merchant else None

    if p_merch and r_merch:
        return p_merch == r_merch
    if p_merch and p_merch in r.description.upper():
        return True
    if r_merch and r_merch in p.description.upper():
        return True
    return False


def _tokenize(text: str) -> set[str]:
    """Extract uppercase alphanumeric tokens excluding common banking stopwords."""
    tokens = set(re.findall(r"[A-Z0-9]+", text.upper()))
    return tokens - STOPWORDS


def _jaccard_similarity(text1: str, text2: str) -> float:
    """Compute token Jaccard similarity between two description texts."""
    t1 = _tokenize(text1)
    t2 = _tokenize(text2)
    if not t1 or not t2:
        return 0.0
    intersection = len(t1 & t2)
    union = len(t1 | t2)
    return intersection / union if union > 0 else 0.0


class RefundOffsetter:
    """Identifies refunds and reversals and offsets them against original purchases."""

    def __init__(
        self,
        *,
        refund_date_window_days: int = 90,
        refund_keywords: list[str] | None = None,
        reversal_keywords: list[str] | None = None,
    ) -> None:
        """Initialize RefundOffsetter.

        Args:
            refund_date_window_days: Maximum calendar day difference for standard pairing.
                Generous default of 90 days allows for slow merchant return cycles.
            refund_keywords: Tokens identifying merchant refunds in narration.
            reversal_keywords: Tokens identifying bank corrections or failed transactions.
                Reversal matching takes precedence over refund matching.

        Raises:
            ValueError: If refund_date_window_days is negative.
        """
        if refund_date_window_days < 0:
            raise ValueError("refund_date_window_days cannot be negative.")

        self.refund_date_window_days = refund_date_window_days

        raw_refund = refund_keywords if refund_keywords is not None else DEFAULT_REFUND_KEYWORDS
        self.refund_keywords = [kw.strip().upper() for kw in raw_refund if kw.strip()]

        raw_reversal = (
            reversal_keywords if reversal_keywords is not None else DEFAULT_REVERSAL_KEYWORDS
        )
        self.reversal_keywords = [kw.strip().upper() for kw in raw_reversal if kw.strip()]

    def offset(
        self,
        transactions: list[Transaction],
        *,
        excluded_ids: set[str] | None = None,
    ) -> list[RefundMatch]:
        """Evaluate transactions and match refund/reversal candidates to purchases.

        Returns one RefundMatch per refund/reversal candidate (only transactions with
        positive amounts and matching refund/reversal keywords).

        Args:
            transactions: List of canonical Transaction objects.
            excluded_ids: Optional set of transaction IDs to skip (e.g., transfers).

        Returns:
            List of RefundMatch results for all identified candidates.

        Raises:
            ValueError: If duplicate transaction IDs are present in transactions.
        """
        if not transactions:
            return []

        # Validate unique transaction IDs
        seen_ids: set[str] = set()
        for t in transactions:
            if t.id in seen_ids:
                raise ValueError(f"Duplicate transaction ID detected: {t.id}")
            seen_ids.add(t.id)

        # Step 1: Identify refund and reversal candidates
        # Reversal keywords take precedence over refund keywords
        candidates: list[tuple[Transaction, RefundType]] = []
        for t in transactions:
            if excluded_ids and t.id in excluded_ids:
                continue
            if t.notes and any(
                tag in t.notes for tag in ("CREDIT_CARD_PAYMENT", "INTERNAL_TRANSFER")
            ):
                continue

            if t.amount > Decimal("0"):
                if _matches_any_keyword(t.description, self.reversal_keywords):
                    candidates.append((t, RefundType.REVERSAL))
                elif _matches_any_keyword(t.description, self.refund_keywords):
                    candidates.append((t, RefundType.REFUND))

        if not candidates:
            return []

        # Available purchase transactions (amount < 0)
        purchases = [
            t
            for t in transactions
            if t.amount < Decimal("0")
            and (not excluded_ids or t.id not in excluded_ids)
            and (
                not t.notes
                or not any(tag in t.notes for tag in ("CREDIT_CARD_PAYMENT", "INTERNAL_TRANSFER"))
            )
        ]

        # Step 2 & 3: Match each candidate to an original purchase
        matches: list[RefundMatch] = []
        matched_purchase_counts: dict[str, int] = defaultdict(int)

        for refund_txn, candidate_type in candidates:
            refund_amt = refund_txn.amount
            best_purchase: Transaction | None = None
            best_confidence = 0.0
            best_tier = 999
            best_jaccard = -1.0
            best_recency = -1

            for p in purchases:
                if p.id == refund_txn.id:
                    continue
                # Date constraint: purchase date must be on or before refund date
                if p.date > refund_txn.date:
                    continue

                p_mag = abs(p.amount)
                # Refund amount must not exceed purchase amount (within 0.01 tolerance)
                if refund_amt > p_mag + Decimal("0.01"):
                    continue

                days_diff = (refund_txn.date - p.date).days
                within_window = 0 <= days_diff <= self.refund_date_window_days
                is_exact = abs(p_mag - refund_amt) <= Decimal("0.01")
                has_merchant = _is_merchant_match(p, refund_txn)

                tier = 999
                confidence = 0.0

                # Match Tiers:
                # Tier 1 (0.95):
                # - Reversal with exact amount within window
                # - Refund with exact amount + merchant match within window
                if candidate_type == RefundType.REVERSAL and is_exact and within_window:
                    tier = 1
                    confidence = 0.95
                elif is_exact and has_merchant and within_window:
                    tier = 1
                    confidence = 0.95
                # Tier 2 (0.85):
                # - Exact amount + date window (merchant unknown / no match)
                elif is_exact and within_window:
                    tier = 2
                    confidence = 0.85
                # Tier 3 (0.80):
                # - Partial amount (< original purchase) + same merchant within window
                elif (not is_exact) and has_merchant and within_window:
                    tier = 3
                    confidence = 0.80
                # Tier 4 (0.70):
                # - Exact amount + merchant, outside date window (late refund)
                elif is_exact and has_merchant and (not within_window):
                    tier = 4
                    confidence = 0.70

                if tier == 999:
                    continue

                # Tiebreaking evaluation:
                # 1. Tier (lower number = higher confidence)
                # 2. Unmatched purchase preferred over already matched purchase
                # 3. Description Jaccard token similarity
                # 4. Most recent purchase date
                jaccard = _jaccard_similarity(p.description, refund_txn.description)
                recency = p.date.toordinal()
                match_count = matched_purchase_counts[p.id]

                # Determine if current candidate purchase beats existing best
                replace = False
                if tier < best_tier:
                    replace = True
                elif tier == best_tier:
                    if best_purchase is not None:
                        best_count = matched_purchase_counts[best_purchase.id]
                        if match_count < best_count:
                            replace = True
                        elif match_count == best_count:
                            if jaccard > best_jaccard + 1e-4:
                                replace = True
                            elif abs(jaccard - best_jaccard) <= 1e-4:
                                if recency > best_recency:
                                    replace = True
                    else:
                        replace = True

                if replace:
                    best_purchase = p
                    best_tier = tier
                    best_confidence = confidence
                    best_jaccard = jaccard
                    best_recency = recency

            if best_purchase is not None:
                offset_val = refund_amt
                matches.append(
                    RefundMatch(
                        refund_id=refund_txn.id,
                        refund_type=candidate_type,
                        matched_purchase_id=best_purchase.id,
                        offset_amount=offset_val,
                        confidence=best_confidence,
                        should_offset=True,
                    )
                )
                matched_purchase_counts[best_purchase.id] += 1
            else:
                matches.append(
                    RefundMatch(
                        refund_id=refund_txn.id,
                        refund_type=candidate_type,
                        matched_purchase_id=None,
                        offset_amount=Decimal("0.00"),
                        confidence=0.0,
                        should_offset=False,
                    )
                )

        return matches

    def apply_offsets(
        self,
        transactions: list[Transaction],
        matches: list[RefundMatch],
    ) -> list[Transaction]:
        """Apply matched offsets to purchases and remove applied refunds.

        Semantics:
        - For each matched refund, the original purchase's negative expense amount is
          reduced by offset_amount (e.g. -5,000 + 5,000 -> 0.00).
        - Clamping with min(0.00, amount + offset) guarantees that an expense is never
          reduced below zero (i.e. never turns into income).
        - Matched refund transactions are removed from the returned list.
        - Unmatched refund transactions are retained with an audit note.
        - Input transaction ordering is strictly preserved for all retained transactions.

        Args:
            transactions: Original canonical Transaction list.
            matches: RefundMatch list produced by offset().

        Returns:
            A new list of adjusted transactions.
        """
        if not transactions:
            return []

        # Index matches by refund ID
        applied_refund_ids = {m.refund_id for m in matches if m.is_offset}
        unmatched_refund_ids = {m.refund_id for m in matches if not m.is_offset}

        # Aggregate cumulative offsets per purchase ID
        purchase_offsets: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for m in matches:
            if m.is_offset and m.matched_purchase_id:
                purchase_offsets[m.matched_purchase_id] += m.offset_amount

        result: list[Transaction] = []
        for t in transactions:
            if t.id in applied_refund_ids:
                # Refund has been applied: remove from transaction list
                continue
            if t.id in unmatched_refund_ids:
                # Unmatched refund: retain but flag in notes for review
                flag = "UNMATCHED_REFUND: manual review required"
                new_notes = f"{t.notes}; {flag}" if t.notes else flag
                result.append(t.model_copy(update={"notes": new_notes}))
            elif t.id in purchase_offsets:
                # Offset original purchase: reduce expense (add positive offset)
                total_offset = purchase_offsets[t.id]
                new_amount = min(Decimal("0.00"), t.amount + total_offset)
                result.append(t.model_copy(update={"amount": new_amount}))
            else:
                result.append(t)

        return result
