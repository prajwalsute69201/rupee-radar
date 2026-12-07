"""Unit tests for internal transfer and credit card bill payment deduplicator."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.analytics.transfer_filter import (
    TransferFilter,
    TransferMatch,
    TransferType,
)
from src.models.transaction import Transaction, TransactionCategory


def _create_txn(
    txn_id: str,
    amount: Decimal,
    description: str = "TRANSFER TO WALLET",
    account: str | None = "savings",
    category: TransactionCategory = TransactionCategory.TRANSFER,
    txn_date: date = date(2024, 1, 1),
) -> Transaction:
    """Helper to create valid Transaction instances."""
    return Transaction(
        id=txn_id,
        date=txn_date,
        amount=amount,
        description=description,
        category=category,
        account=account,
    )


class TestTransferModels:
    """Test TransferMatch model validation, properties, and immutability."""

    def test_transfer_match_is_excluded_property(self) -> None:
        match = TransferMatch(
            transaction_id="tx1",
            transfer_type=TransferType.INTERNAL_TRANSFER,
            peer_transaction_id="tx2",
            confidence=0.90,
            should_exclude=True,
        )
        assert match.is_excluded is True

        not_transfer = match.model_copy(update={"should_exclude": False})
        assert not_transfer.is_excluded is False

    def test_transfer_match_is_frozen(self) -> None:
        match = TransferMatch(
            transaction_id="tx1",
            transfer_type=TransferType.CREDIT_CARD_PAYMENT,
            confidence=0.85,
            should_exclude=True,
        )
        with pytest.raises(ValidationError):
            match.should_exclude = False  # type: ignore[misc]


class TestTransferFilter:
    """Unit tests covering credit card payment detection, internal transfer pairing, and edge cases."""

    def test_constructor_validation(self) -> None:
        with pytest.raises(ValueError, match="transfer_date_window_days cannot be negative"):
            TransferFilter(transfer_date_window_days=-1)

    def test_cc_payment_detection_linked(self) -> None:
        """CC payment detection: Transaction(amount=-10000, description='CC PAYMENT HDFC', account='savings') -> CREDIT_CARD_PAYMENT, should_exclude=True."""
        txn = _create_txn(
            txn_id="tx1",
            amount=Decimal("-10000.00"),
            description="CC PAYMENT HDFC",
            account="savings",
            category=TransactionCategory.TRANSFER,
        )
        filter_engine = TransferFilter(card_accounts_linked=True)
        results = filter_engine.filter([txn])

        assert len(results) == 1
        res = results[0]
        assert res.transaction_id == "tx1"
        assert res.transfer_type == TransferType.CREDIT_CARD_PAYMENT
        assert res.should_exclude is True
        assert res.confidence == 0.85
        assert res.peer_transaction_id is None

    def test_cc_payment_with_card_not_linked(self) -> None:
        """CC payment with card not linked: same input with card_accounts_linked=False -> CREDIT_CARD_PAYMENT, should_exclude=False."""
        txn = _create_txn(
            txn_id="tx1",
            amount=Decimal("-10000.00"),
            description="CC PAYMENT HDFC",
            account="savings",
            category=TransactionCategory.TRANSFER,
        )
        filter_engine = TransferFilter(card_accounts_linked=False)
        results = filter_engine.filter([txn])

        assert len(results) == 1
        res = results[0]
        assert res.transfer_type == TransferType.CREDIT_CARD_PAYMENT
        assert res.should_exclude is False
        assert res.confidence == 0.85

    def test_internal_transfer_pairing(self) -> None:
        """Internal transfer pairing: -5000 (savings) and +5000 (wallet) within 3 days -> both INTERNAL_TRANSFER, should_exclude=True."""
        t1 = _create_txn(
            txn_id="tx1",
            amount=Decimal("-5000.00"),
            account="savings",
            txn_date=date(2024, 1, 1),
        )
        t2 = _create_txn(
            txn_id="tx2",
            amount=Decimal("5000.00"),
            account="wallet",
            txn_date=date(2024, 1, 2),
        )
        filter_engine = TransferFilter(transfer_date_window_days=3)
        results = filter_engine.filter([t1, t2])

        assert len(results) == 2
        r1, r2 = results
        assert r1.transfer_type == TransferType.INTERNAL_TRANSFER
        assert r1.should_exclude is True
        assert r1.peer_transaction_id == "tx2"
        assert r1.confidence == 0.90

        assert r2.transfer_type == TransferType.INTERNAL_TRANSFER
        assert r2.should_exclude is True
        assert r2.peer_transaction_id == "tx1"
        assert r2.confidence == 0.90

    def test_no_pairing_when_same_account(self) -> None:
        """No pairing when same account: both account='savings' -> NOT_TRANSFER."""
        t1 = _create_txn("tx1", Decimal("-5000.00"), account="savings")
        t2 = _create_txn("tx2", Decimal("5000.00"), account="savings")

        filter_engine = TransferFilter()
        results = filter_engine.filter([t1, t2])

        assert len(results) == 2
        assert results[0].transfer_type == TransferType.NOT_TRANSFER
        assert results[0].should_exclude is False
        assert results[1].transfer_type == TransferType.NOT_TRANSFER
        assert results[1].should_exclude is False

    def test_no_pairing_when_amount_differs(self) -> None:
        """No pairing when amount differs: -5000 vs +4999 -> NOT_TRANSFER."""
        t1 = _create_txn("tx1", Decimal("-5000.00"), account="savings")
        t2 = _create_txn("tx2", Decimal("4999.00"), account="wallet")

        filter_engine = TransferFilter()
        results = filter_engine.filter([t1, t2])

        assert len(results) == 2
        assert results[0].transfer_type == TransferType.NOT_TRANSFER
        assert results[1].transfer_type == TransferType.NOT_TRANSFER

    def test_ambiguous_multiple_peers(self) -> None:
        """Ambiguous multiple peers: three ₹5000 credits from different accounts -> no pairing, NOT_TRANSFER."""
        debit = _create_txn("d1", Decimal("-5000.00"), account="savings")
        c1 = _create_txn("c1", Decimal("5000.00"), account="wallet1")
        c2 = _create_txn("c2", Decimal("5000.00"), account="wallet2")
        c3 = _create_txn("c3", Decimal("5000.00"), account="wallet3")

        filter_engine = TransferFilter()
        results = filter_engine.filter([debit, c1, c2, c3])

        assert len(results) == 4
        assert all(r.transfer_type == TransferType.NOT_TRANSFER for r in results)
        assert all(r.should_exclude is False for r in results)

    def test_missing_account(self) -> None:
        """Missing account: one transaction has account=None -> NOT_TRANSFER, no exception."""
        t1 = _create_txn("tx1", Decimal("-5000.00"), account=None)
        t2 = _create_txn("tx2", Decimal("5000.00"), account="wallet")

        filter_engine = TransferFilter()
        results = filter_engine.filter([t1, t2])

        assert len(results) == 2
        assert results[0].transfer_type == TransferType.NOT_TRANSFER
        assert results[1].transfer_type == TransferType.NOT_TRANSFER

    def test_duplicate_ids_raise_value_error(self) -> None:
        """Duplicate IDs: raises ValueError."""
        t1 = _create_txn("tx1", Decimal("-5000.00"), account="savings")
        t2 = _create_txn("tx1", Decimal("5000.00"), account="wallet")

        filter_engine = TransferFilter()
        with pytest.raises(ValueError, match="Duplicate transaction ID detected: tx1"):
            filter_engine.filter([t1, t2])

    def test_empty_input(self) -> None:
        """Empty input: filter([]) -> []."""
        filter_engine = TransferFilter()
        assert filter_engine.filter([]) == []
        assert filter_engine.filter_and_clean([]) == []

    def test_filter_and_clean_preserves_order(self) -> None:
        """filter_and_clean preserves order: verify output order matches input minus excluded."""
        t1 = _create_txn(
            "t1", Decimal("-100.00"), description="COFFEE", category=TransactionCategory.DINING
        )
        t2 = _create_txn(
            "t2", Decimal("-5000.00"), account="savings", description="TRANSFER TO WALLET"
        )
        t3 = _create_txn(
            "t3", Decimal("-200.00"), description="BOOK", category=TransactionCategory.SHOPPING
        )
        t4 = _create_txn(
            "t4", Decimal("5000.00"), account="wallet", description="TRANSFER FROM SAVINGS"
        )
        t5 = _create_txn("t5", Decimal("-10000.00"), description="CC PAYMENT HDFC")

        filter_engine = TransferFilter(card_accounts_linked=True)
        cleaned = filter_engine.filter_and_clean([t1, t2, t3, t4, t5])

        # t2 and t4 are paired internal transfers (excluded)
        # t5 is CC payment (excluded)
        # t1 and t3 are regular spending (retained in order)
        assert len(cleaned) == 2
        assert [t.id for t in cleaned] == ["t1", "t3"]

    def test_date_window_cutoff(self) -> None:
        """Transactions outside transfer_date_window_days are not paired."""
        t1 = _create_txn("tx1", Decimal("-5000.00"), account="savings", txn_date=date(2024, 1, 1))
        t2 = _create_txn("tx2", Decimal("5000.00"), account="wallet", txn_date=date(2024, 1, 10))

        filter_engine = TransferFilter(transfer_date_window_days=3)
        results = filter_engine.filter([t1, t2])

        assert all(r.transfer_type == TransferType.NOT_TRANSFER for r in results)

    def test_zero_amount_not_paired(self) -> None:
        t1 = _create_txn("tx1", Decimal("0.00"), account="savings")
        t2 = _create_txn("tx2", Decimal("0.00"), account="wallet")

        filter_engine = TransferFilter()
        results = filter_engine.filter([t1, t2])

        assert all(r.transfer_type == TransferType.NOT_TRANSFER for r in results)
