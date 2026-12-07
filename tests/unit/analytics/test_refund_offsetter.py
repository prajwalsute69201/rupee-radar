"""Unit tests for refund and reversal offsetting layer."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.analytics.refund_offsetter import (
    RefundMatch,
    RefundOffsetter,
    RefundType,
)
from src.models.transaction import Transaction, TransactionCategory


def _create_txn(
    txn_id: str,
    amount: Decimal,
    description: str = "AMAZON PURCHASE",
    merchant: str | None = None,
    txn_date: date = date(2024, 1, 1),
    category: TransactionCategory = TransactionCategory.SHOPPING,
    account: str | None = "savings",
    notes: str | None = None,
) -> Transaction:
    """Helper to create valid Transaction instances."""
    return Transaction(
        id=txn_id,
        date=txn_date,
        amount=amount,
        description=description,
        category=category,
        merchant=merchant,
        account=account,
        notes=notes,
    )


class TestRefundModels:
    """Test RefundMatch model immutability and property behaviors."""

    def test_refund_match_is_offset_property(self) -> None:
        matched = RefundMatch(
            refund_id="r1",
            refund_type=RefundType.REFUND,
            matched_purchase_id="p1",
            offset_amount=Decimal("5000.00"),
            confidence=0.95,
            should_offset=True,
        )
        assert matched.is_offset is True

        unmatched = RefundMatch(
            refund_id="r2",
            refund_type=RefundType.REFUND,
            matched_purchase_id=None,
            offset_amount=Decimal("0.00"),
            confidence=0.0,
            should_offset=False,
        )
        assert unmatched.is_offset is False

    def test_refund_match_is_frozen(self) -> None:
        match = RefundMatch(
            refund_id="r1",
            refund_type=RefundType.REFUND,
            matched_purchase_id="p1",
            offset_amount=Decimal("5000.00"),
            confidence=0.95,
            should_offset=True,
        )
        with pytest.raises(ValidationError):
            match.should_offset = False  # type: ignore[misc]


class TestRefundOffsetter:
    """Test suite for RefundOffsetter candidate detection, matching, and offset application."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match="refund_date_window_days cannot be negative"):
            RefundOffsetter(refund_date_window_days=-1)

    def test_full_refund_matched(self) -> None:
        """Full refund matched: purchase -5000 (AMAZON), refund +5000 (REFUND AMAZON) -> REFUND, confidence 0.95."""
        p = _create_txn(
            "p1",
            Decimal("-5000.00"),
            description="AMAZON PURCHASE",
            merchant="AMAZON",
            txn_date=date(2024, 1, 1),
        )
        r = _create_txn(
            "r1",
            Decimal("5000.00"),
            description="REFUND AMAZON",
            merchant="AMAZON",
            txn_date=date(2024, 1, 10),
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([p, r])

        assert len(matches) == 1
        m = matches[0]
        assert m.refund_id == "r1"
        assert m.refund_type == RefundType.REFUND
        assert m.matched_purchase_id == "p1"
        assert m.offset_amount == Decimal("5000.00")
        assert m.confidence == 0.95
        assert m.should_offset is True
        assert m.is_offset is True

    def test_reversal(self) -> None:
        """Reversal: +1000 with REVERSAL UPI FAILED -> REVERSAL, matched to -1000 debit, confidence=0.95."""
        debit = _create_txn(
            "d1",
            Decimal("-1000.00"),
            description="UPI OUTFLOW TO MERCHANT",
            txn_date=date(2024, 1, 1),
        )
        rev = _create_txn(
            "rev1",
            Decimal("1000.00"),
            description="REVERSAL UPI FAILED",
            txn_date=date(2024, 1, 1),
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([debit, rev])

        assert len(matches) == 1
        m = matches[0]
        assert m.refund_id == "rev1"
        assert m.refund_type == RefundType.REVERSAL
        assert m.matched_purchase_id == "d1"
        assert m.offset_amount == Decimal("1000.00")
        assert m.confidence == 0.95
        assert m.should_offset is True

    def test_partial_refund(self) -> None:
        """Partial refund: purchase -5000, refund +2000 -> matched, offset_amount=2000, confidence=0.80."""
        p = _create_txn(
            "p1",
            Decimal("-5000.00"),
            description="FLIPKART ORDER 123",
            merchant="FLIPKART",
            txn_date=date(2024, 1, 1),
        )
        r = _create_txn(
            "r1",
            Decimal("2000.00"),
            description="RFD FLIPKART ORDER 123",
            merchant="FLIPKART",
            txn_date=date(2024, 1, 15),
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([p, r])

        assert len(matches) == 1
        m = matches[0]
        assert m.refund_id == "r1"
        assert m.refund_type == RefundType.REFUND
        assert m.matched_purchase_id == "p1"
        assert m.offset_amount == Decimal("2000.00")
        assert m.confidence == 0.80
        assert m.should_offset is True

    def test_no_match(self) -> None:
        """No match: refund +5000 with no corresponding purchase -> should_offset=False, confidence=0.0."""
        r = _create_txn(
            "r1",
            Decimal("5000.00"),
            description="REFUND UNKNOWN STORE",
            txn_date=date(2024, 1, 15),
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([r])

        assert len(matches) == 1
        m = matches[0]
        assert m.refund_id == "r1"
        assert m.refund_type == RefundType.REFUND
        assert m.matched_purchase_id is None
        assert m.offset_amount == Decimal("0.00")
        assert m.confidence == 0.0
        assert m.should_offset is False
        assert m.is_offset is False

    def test_outside_date_window(self) -> None:
        """Outside date window: purchase 100 days ago, refund today, window=90 -> confidence=0.70, should_offset=True."""
        today = date(2024, 5, 1)
        p_date = today - timedelta(days=100)
        p = _create_txn(
            "p1",
            Decimal("-5000.00"),
            description="AMAZON ORDER",
            merchant="AMAZON",
            txn_date=p_date,
        )
        r = _create_txn(
            "r1",
            Decimal("5000.00"),
            description="REFUND AMAZON",
            merchant="AMAZON",
            txn_date=today,
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter(refund_date_window_days=90)
        matches = offsetter.offset([p, r])

        assert len(matches) == 1
        m = matches[0]
        assert m.refund_id == "r1"
        assert m.matched_purchase_id == "p1"
        assert m.confidence == 0.70
        assert m.should_offset is True
        assert m.offset_amount == Decimal("5000.00")

    def test_refund_greater_than_purchase(self) -> None:
        """Refund > purchase: refund +6000, purchase -5000 -> no match (data error)."""
        p = _create_txn(
            "p1",
            Decimal("-5000.00"),
            description="AMAZON ORDER",
            merchant="AMAZON",
            txn_date=date(2024, 1, 1),
        )
        r = _create_txn(
            "r1",
            Decimal("6000.00"),
            description="REFUND AMAZON",
            merchant="AMAZON",
            txn_date=date(2024, 1, 10),
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([p, r])

        assert len(matches) == 1
        m = matches[0]
        assert m.matched_purchase_id is None
        assert m.confidence == 0.0
        assert m.should_offset is False

    def test_apply_offsets(self) -> None:
        """apply_offsets: purchase -5000 + refund +5000 -> purchase becomes 0, refund removed, length decreases by 1."""
        p = _create_txn("p1", Decimal("-5000.00"), description="STORE PURCHASE")
        r = _create_txn("r1", Decimal("5000.00"), description="REFUND STORE PURCHASE")
        offsetter = RefundOffsetter()
        matches = offsetter.offset([p, r])
        assert len(matches) == 1
        assert matches[0].is_offset is True

        cleaned = offsetter.apply_offsets([p, r], matches)
        assert len(cleaned) == 1
        assert cleaned[0].id == "p1"
        assert cleaned[0].amount == Decimal("0.00")

    def test_empty_input(self) -> None:
        """Empty input: offset([]) -> []."""
        offsetter = RefundOffsetter()
        assert offsetter.offset([]) == []
        assert offsetter.apply_offsets([], []) == []

    def test_duplicate_ids(self) -> None:
        """Duplicate IDs: raises ValueError."""
        t1 = _create_txn("tx1", Decimal("-5000.00"))
        t2 = _create_txn("tx1", Decimal("5000.00"), description="REFUND")
        offsetter = RefundOffsetter()
        with pytest.raises(ValueError, match="Duplicate transaction ID detected: tx1"):
            offsetter.offset([t1, t2])

    def test_same_day_reversal(self) -> None:
        """Same-day refund/reversal: purchase and reversal on same date are permitted (date <=)."""
        d = _create_txn(
            "d1", Decimal("-250.00"), description="UPI PAYMENT", txn_date=date(2024, 2, 1)
        )
        rev = _create_txn(
            "rev1", Decimal("250.00"), description="REV UPI PAYMENT", txn_date=date(2024, 2, 1)
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([d, rev])

        assert len(matches) == 1
        assert matches[0].matched_purchase_id == "d1"
        assert matches[0].confidence == 0.95

    def test_multiple_partial_refunds_cumulative(self) -> None:
        """Multiple partial refunds over time cumulatively reduce purchase amount."""
        p = _create_txn(
            "p1",
            Decimal("-5000.00"),
            description="LAPTOP PURCHASE",
            merchant="DELL",
            txn_date=date(2024, 1, 1),
        )
        r1 = _create_txn(
            "r1",
            Decimal("2000.00"),
            description="REFUND DELL PART 1",
            merchant="DELL",
            txn_date=date(2024, 1, 10),
        )
        r2 = _create_txn(
            "r2",
            Decimal("3000.00"),
            description="REFUND DELL PART 2",
            merchant="DELL",
            txn_date=date(2024, 1, 20),
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([p, r1, r2])

        assert len(matches) == 2
        assert matches[0].matched_purchase_id == "p1"
        assert matches[1].matched_purchase_id == "p1"

        cleaned = offsetter.apply_offsets([p, r1, r2], matches)
        assert len(cleaned) == 1
        assert cleaned[0].id == "p1"
        assert cleaned[0].amount == Decimal("0.00")

    def test_over_offsetting_defensive_clamp(self) -> None:
        """Defensive clamp in apply_offsets ensures purchase amount never becomes positive."""
        p = _create_txn("p1", Decimal("-5000.00"))
        # Artificially created matches representing duplicate refunds of 5000
        m1 = RefundMatch(
            refund_id="r1",
            refund_type=RefundType.REFUND,
            matched_purchase_id="p1",
            offset_amount=Decimal("5000.00"),
            confidence=0.95,
            should_offset=True,
        )
        m2 = RefundMatch(
            refund_id="r2",
            refund_type=RefundType.REFUND,
            matched_purchase_id="p1",
            offset_amount=Decimal("5000.00"),
            confidence=0.95,
            should_offset=True,
        )
        r1 = _create_txn("r1", Decimal("5000.00"), description="REFUND 1")
        r2 = _create_txn("r2", Decimal("5000.00"), description="REFUND 2")

        offsetter = RefundOffsetter()
        cleaned = offsetter.apply_offsets([p, r1, r2], [m1, m2])

        assert len(cleaned) == 1
        assert cleaned[0].amount == Decimal("0.00")

    def test_unmatched_refund_notes_flagged(self) -> None:
        """Unmatched refunds are retained in apply_offsets with updated notes."""
        r = _create_txn(
            "r1",
            Decimal("300.00"),
            description="REFUND MYSTERY",
            notes="Initial user note",
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([r])

        cleaned = offsetter.apply_offsets([r], matches)
        assert len(cleaned) == 1
        assert cleaned[0].notes is not None
        assert "Initial user note" in cleaned[0].notes
        assert "UNMATCHED_REFUND: manual review required" in cleaned[0].notes

    def test_order_preservation_in_apply_offsets(self) -> None:
        """apply_offsets preserves relative input order for non-removed transactions."""
        t1 = _create_txn("t1", Decimal("-100.00"), description="GROCERIES")
        p = _create_txn("p1", Decimal("-5000.00"), description="PHONE")
        t2 = _create_txn("t2", Decimal("-200.00"), description="BOOKS")
        r = _create_txn("r1", Decimal("5000.00"), description="REFUND PHONE")
        t3 = _create_txn("t3", Decimal("-300.00"), description="DINING")

        offsetter = RefundOffsetter()
        matches = offsetter.offset([t1, p, t2, r, t3])
        cleaned = offsetter.apply_offsets([t1, p, t2, r, t3], matches)

        assert [t.id for t in cleaned] == ["t1", "p1", "t2", "t3"]
        assert cleaned[1].amount == Decimal("0.00")

    def test_reversal_precedence_over_refund(self) -> None:
        """When narration contains both REVERSAL and REFUND keywords, REVERSAL takes precedence."""
        r = _create_txn(
            "r1",
            Decimal("500.00"),
            description="REVERSAL OF REFUND CHARGE FAILED",
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([r])

        assert len(matches) == 1
        assert matches[0].refund_type == RefundType.REVERSAL

    def test_rbi_p1502_keyword_recognized(self) -> None:
        """RBI purpose code P1502 identifies merchant non-import refunds."""
        p = _create_txn(
            "p1", Decimal("-2500.00"), description="FOREIGN TXN", txn_date=date(2024, 1, 1)
        )
        r = _create_txn(
            "r1",
            Decimal("2500.00"),
            description="P1502 INWARD REMITTANCE",
            txn_date=date(2024, 1, 5),
            category=TransactionCategory.INCOME,
        )
        offsetter = RefundOffsetter()
        matches = offsetter.offset([p, r])

        assert len(matches) == 1
        assert matches[0].refund_type == RefundType.REFUND
        assert matches[0].matched_purchase_id == "p1"
        assert matches[0].confidence == 0.85
