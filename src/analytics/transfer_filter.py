"""Internal transfer and credit card bill payment deduplication layer.

This module identifies and filters out double-counted transactions arising from:
1. Credit Card Bill Payments:
   When a user pays a credit card bill from their savings/current account, two entries appear:
   a debit (-₹10,000) from the bank account and a credit (+₹10,000) on the card account.
   Summing all bank and card debits double-counts the ₹10,000 — once as the bill settlement,
   and once as the underlying card purchases (groceries, dining, shopping).
2. Internal Account Transfers:
   Moving money between user-owned accounts (e.g. ₹5,000 from Savings to a Digital Wallet or
   Fixed Deposit) produces paired rows with opposite signs that cancel out. Classifying and
   excluding them prevents transfers from inflating spending and income aggregates.

Design Principles:
- Account Field Grounding:
  Internal transfer pairing requires the `account` attribute on both transactions. If either
  is None (e.g. single-statement imports), pairing cannot be proven and the transaction is
  conservatively preserved as NOT_TRANSFER.
- Mutual Uniqueness over Guessing:
  If a debit could match multiple credits (e.g. three ₹5,000 transfers within the date window),
  the filter refrains from arbitrary pairing, marking all candidates as NOT_TRANSFER to protect
  audit integrity.
- Configurable Card Account Linking:
  If credit card statements are not imported, excluding the bill payment from bank statements
  would hide all card spending. The `card_accounts_linked` toggle controls whether card bill
  payments are excluded (`should_exclude=True`) or retained for spending analytics.
- Preservation of Input Order:
  All filter methods return results strictly aligned with input transaction positions.

Integration Contract (Downstream Analytics Pipeline):
    ```python
    # In the analytics pipeline (prior to recurring detection and insights):
    filter_matches = transfer_filter.filter(transactions)
    clean_transactions = transfer_filter.filter_and_clean(transactions)

    # clean_transactions is used for spending totals, monthly metrics, and insights.
    # filter_matches records audit trails and exclusion reasons.
    ```
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.models.transaction import Transaction, TransactionCategory

DEFAULT_CREDIT_CARD_KEYWORDS: list[str] = [
    "CC PAYMENT",
    "CREDIT CARD",
    "CARD PAYMENT",
    "CARD BILL",
    "BILLDESK",
    "CRED CLUB",
]


class TransferType(StrEnum):
    """Classification of internal transfers and credit card bill settlements."""

    INTERNAL_TRANSFER = "INTERNAL_TRANSFER"
    CREDIT_CARD_PAYMENT = "CREDIT_CARD_PAYMENT"
    NOT_TRANSFER = "NOT_TRANSFER"


class TransferMatch(BaseModel):
    """Classification and exclusion outcome for an individual transaction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    transaction_id: str = Field(description="Unique identifier of the evaluated transaction")
    transfer_type: TransferType = Field(description="Identified transfer classification type")
    peer_transaction_id: str | None = Field(
        default=None,
        description="ID of the paired counterpart transaction for internal transfers",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Detection confidence score between 0.0 and 1.0",
    )
    should_exclude: bool = Field(
        description="True if transaction must be excluded from spending and income analytics",
    )

    @property
    def is_excluded(self) -> bool:
        """Return True if transaction is excluded from spending totals."""
        return self.should_exclude


class TransferFilter:
    """Detects and excludes credit card payments and paired internal account transfers."""

    def __init__(
        self,
        *,
        transfer_date_window_days: int = 3,
        credit_card_keywords: list[str] | None = None,
        card_accounts_linked: bool = True,
    ) -> None:
        """Initialize TransferFilter.

        Args:
            transfer_date_window_days: Maximum calendar day difference for pairing (default 3).
            credit_card_keywords: Substrings identifying credit card bill payments in narration.
            card_accounts_linked: If True, excludes credit card bill debits assuming underlying
                card purchases are separately imported. If False, retains bill debits to avoid
                hiding card spending when card statements are missing.
        """
        if transfer_date_window_days < 0:
            raise ValueError("transfer_date_window_days cannot be negative.")

        self.transfer_date_window_days = transfer_date_window_days
        raw_keywords = (
            credit_card_keywords
            if credit_card_keywords is not None
            else DEFAULT_CREDIT_CARD_KEYWORDS
        )
        self.credit_card_keywords = [kw.strip().upper() for kw in raw_keywords if kw.strip()]
        self.card_accounts_linked = card_accounts_linked

    def filter(self, transactions: list[Transaction]) -> list[TransferMatch]:
        """Evaluate transactions and identify internal transfers and card bill payments.

        Args:
            transactions: List of canonical Transaction objects.

        Returns:
            List of TransferMatch objects in the exact same order as input transactions.

        Raises:
            ValueError: If duplicate transaction IDs are present in the input list.
        """
        if not transactions:
            return []

        # Validate unique transaction IDs
        seen_ids: set[str] = set()
        for t in transactions:
            if t.id in seen_ids:
                raise ValueError(f"Duplicate transaction ID detected: {t.id}")
            seen_ids.add(t.id)

        n = len(transactions)
        matches: list[TransferMatch | None] = [None] * n

        # Step 1: Credit card payment detection
        for i, t in enumerate(transactions):
            if t.amount < Decimal("0"):
                desc_upper = t.description.upper()
                is_cc_keyword = any(kw in desc_upper for kw in self.credit_card_keywords)
                is_transfer_category = t.category in (
                    TransactionCategory.TRANSFER,
                    TransactionCategory.OTHER,
                )
                if is_cc_keyword and is_transfer_category:
                    matches[i] = TransferMatch(
                        transaction_id=t.id,
                        transfer_type=TransferType.CREDIT_CARD_PAYMENT,
                        peer_transaction_id=None,
                        confidence=0.85,
                        should_exclude=self.card_accounts_linked,
                    )

        # Step 2: Internal transfer pairing
        # Sort eligible transactions by date so each candidate only scans peers within
        # +/- transfer_date_window_days (avoiding O(n^2) scanning on multi-year statements).
        eligible = [
            (t.date.toordinal(), i)
            for i, t in enumerate(transactions)
            if matches[i] is None and t.amount != Decimal("0") and t.account is not None
        ]
        eligible.sort()
        window = self.transfer_date_window_days

        candidates: dict[int, list[int]] = defaultdict(list)
        for pos, (ord1, i) in enumerate(eligible):
            t1 = transactions[i]
            hi_ord = ord1 + window
            for pos2 in range(pos + 1, len(eligible)):
                ord2, j = eligible[pos2]
                if ord2 > hi_ord:
                    break
                t2 = transactions[j]
                if t1.account == t2.account:
                    continue
                # Must be opposite signs: one outflow, one inflow
                if not ((t1.amount < 0 < t2.amount) or (t1.amount > 0 > t2.amount)):
                    continue
                # Must match absolute amount within Decimal("0.01") tolerance
                if abs(abs(t1.amount) - abs(t2.amount)) > Decimal("0.01"):
                    continue

                candidates[i].append(j)
                candidates[j].append(i)

        # Pair only if mutually unique: i has exactly 1 candidate (j), and j has exactly 1 candidate (i)
        paired: set[int] = set()
        for i, peer_list in candidates.items():
            if len(peer_list) == 1:
                j = peer_list[0]
                if len(candidates.get(j, [])) == 1 and candidates[j][0] == i:
                    if i not in paired and j not in paired:
                        t1 = transactions[i]
                        t2 = transactions[j]
                        matches[i] = TransferMatch(
                            transaction_id=t1.id,
                            transfer_type=TransferType.INTERNAL_TRANSFER,
                            peer_transaction_id=t2.id,
                            confidence=0.90,
                            should_exclude=True,
                        )
                        matches[j] = TransferMatch(
                            transaction_id=t2.id,
                            transfer_type=TransferType.INTERNAL_TRANSFER,
                            peer_transaction_id=t1.id,
                            confidence=0.90,
                            should_exclude=True,
                        )
                        paired.add(i)
                        paired.add(j)

        # Step 3: Populate NOT_TRANSFER for any remaining transactions
        result: list[TransferMatch] = []
        for i, t in enumerate(transactions):
            m = matches[i]
            if m is None:
                m = TransferMatch(
                    transaction_id=t.id,
                    transfer_type=TransferType.NOT_TRANSFER,
                    peer_transaction_id=None,
                    confidence=0.0,
                    should_exclude=False,
                )
            result.append(m)

        return result

    def filter_and_clean(self, transactions: list[Transaction]) -> list[Transaction]:
        """Return non-excluded transactions for downstream spending analytics.

        Preserves original input ordering.

        Args:
            transactions: List of canonical Transaction objects.

        Returns:
            List of transactions excluding internal transfers and card bill payments.
        """
        matches = self.filter(transactions)
        excluded_ids = {m.transaction_id for m in matches if m.should_exclude}
        return [t for t in transactions if t.id not in excluded_ids]
