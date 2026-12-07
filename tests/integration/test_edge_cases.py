"""Edge-case integration tests for refund deduction, CC bill exclusion, and single-month handling."""

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.analytics.transfer_filter import TransferType
from src.models.insights import InsightSeverity
from src.models.transaction import TransactionCategory

from .conftest import PipelineRunner


def _write_csv(tmp_path: Path, name: str, content: str) -> Path:
    """Write a UTF-8 CSV fixture to a pytest function-scoped temporary directory."""
    csv_path = tmp_path / name
    csv_path.write_text(content.strip() + "\n", encoding="utf-8")
    return csv_path


@pytest.fixture
def refund_scenario_csv(tmp_path: Path) -> Path:
    """Minimal CSV pairing a ₹5,000 Amazon purchase with a full ₹5,000 refund in April 2024."""
    return _write_csv(
        tmp_path,
        "refund_scenario.csv",
        """
Date,Description,Amount,Account
2024-04-01,POS DEBIT VISA AMZN MKTP US,-5000.00,Savings
2024-04-15,REFUND AMZN MKTP US,5000.00,Savings
""",
    )


@pytest.fixture
def cc_payment_csv(tmp_path: Path) -> Path:
    """Minimal CSV pairing ₹2,500 in card purchases with a matching ₹2,500 CC bill payment."""
    return _write_csv(
        tmp_path,
        "cc_payment.csv",
        """
Date,Description,Amount,Account
2024-04-01,POS DEBIT VISA AMZN MKTP US,-2000.00,CreditCard
2024-04-05,POS DEBIT VISA SWIGGY ORDER,-500.00,CreditCard
2024-04-15,CC PAYMENT HDFC CREDIT CARD,-2500.00,Savings
""",
    )


@pytest.fixture
def single_month_csv(tmp_path: Path) -> Path:
    """Realistic 10-row April 2024 statement covering salary, UPI, POS, and NACH mandate."""
    return _write_csv(
        tmp_path,
        "single_month.csv",
        """
Date,Description,Amount,Account
2024-04-01,NEFT CR:HDFC0001234 SALARY CREDIT,90000.00,Savings
2024-04-03,NACH DR HDFC0000123456789012 LANDLORD RENT,-20000.00,Savings
2024-04-05,UPI/P2M/123456789012/swiggy@ybl/Dinner,-650.00,Savings
2024-04-08,UPI/P2M/123456789013/bigbasket@icici/Groceries,-3200.00,Savings
2024-04-10,UPI/P2M/123456789014/netflix@icici/Autopay,-649.00,Savings
2024-04-12,POS DEBIT VISA AMZN MKTP US,-4500.00,Savings
2024-04-15,UPI/P2M/123456789015/uber@paytm/Airport,-780.00,Savings
2024-04-18,NACH DR HDFC0000123456789013 BESCOM ELECTRICITY,-1450.00,Savings
2024-04-22,UPI/P2M/123456789016/zomato@ybl/Lunch,-520.00,Savings
2024-04-28,POS DEBIT VISA APOLLO PHARMACY,-1100.00,Savings
""",
    )


class TestRefundDeduction:
    """Verify merchant refunds offset spending without inflating income or double-counting."""

    def test_refund_does_not_inflate_income(
        self, run_pipeline: PipelineRunner, refund_scenario_csv: Path
    ) -> None:
        """Prevents classic double-counting where a matched refund is booked as INCOME."""
        result = run_pipeline(refund_scenario_csv)

        assert result.manifest is not None
        assert result.manifest.total_income == Decimal("0.00")

    def test_refund_reduces_expense_total(
        self, run_pipeline: PipelineRunner, refund_scenario_csv: Path
    ) -> None:
        """Prevents gross spend inflation when Task 5.2 matches a refund but Task 5.3 ignores it."""
        result = run_pipeline(refund_scenario_csv)

        assert result.manifest is not None
        assert result.manifest.total_expenses == Decimal("0.00")

    def test_refund_reduces_category_spend(
        self, run_pipeline: PipelineRunner, refund_scenario_csv: Path
    ) -> None:
        """Ensures net-zero SHOPPING spend propagates to category breakdowns and rankings."""
        result = run_pipeline(refund_scenario_csv)

        assert result.manifest is not None
        shopping_rankings = [
            c for c in result.manifest.top_categories if c.category == TransactionCategory.SHOPPING
        ]
        shopping_monthly = [
            b
            for b in result.monthly_metrics[0].by_category
            if b.category == TransactionCategory.SHOPPING
        ]
        assert sum((c.total_amount for c in shopping_rankings), Decimal("0.00")) == Decimal("0.00")
        assert sum((b.total for b in shopping_monthly), Decimal("0.00")) == Decimal("0.00")

    def test_refund_removed_from_transaction_list(
        self, run_pipeline: PipelineRunner, refund_scenario_csv: Path
    ) -> None:
        """Ensures matched refund rows are removed so rankings do not count them twice."""
        result = run_pipeline(refund_scenario_csv)

        assert len(result.offset_transactions) == 1

    def test_partial_refund_offsets_proportionally(
        self, run_pipeline: PipelineRunner, tmp_path: Path
    ) -> None:
        """Verifies partial refunds (₹2,000 on ₹5,000) leave exact net spend (₹3,000)."""
        partial_csv = _write_csv(
            tmp_path,
            "partial_refund.csv",
            """
Date,Description,Amount,Account
2024-04-01,POS DEBIT VISA AMZN MKTP US,-5000.00,Savings
2024-04-12,REFUND AMZN MKTP US,2000.00,Savings
""",
        )
        result = run_pipeline(partial_csv)

        assert result.manifest is not None
        assert result.manifest.total_expenses == Decimal("3000.00")

    def test_unmatched_refund_remains_as_income_or_flagged(
        self, run_pipeline: PipelineRunner, tmp_path: Path
    ) -> None:
        """Prevents dropping prior-period unmatched refunds; retains row flagged for review."""
        unmatched_csv = _write_csv(
            tmp_path,
            "unmatched_refund.csv",
            """
Date,Description,Amount,Account
2024-04-15,REFUND AMZN MKTP US,5000.00,Savings
""",
        )
        result = run_pipeline(unmatched_csv)

        assert len(result.refund_matches) == 1
        assert result.refund_matches[0].should_offset is False
        assert len(result.offset_transactions) == 1
        assert "UNMATCHED_REFUND" in (result.offset_transactions[0].notes or "")


class TestCreditCardPaymentExclusion:
    """Verify credit card bill payments do not double-count card spend when cards are linked."""

    def test_cc_payment_excluded_from_expenses(
        self, run_pipeline: PipelineRunner, cc_payment_csv: Path
    ) -> None:
        """Prevents double-counting ₹2,500 card purchases plus the ₹2,500 CC settlement debit."""
        result = run_pipeline(cc_payment_csv)

        assert result.manifest is not None
        assert result.manifest.total_expenses == Decimal("2500.00")

    def test_cc_payment_not_in_category_breakdown(
        self, run_pipeline: PipelineRunner, cc_payment_csv: Path
    ) -> None:
        """Ensures only underlying card spend categories (SHOPPING + DINING) sum to ₹2,500."""
        result = run_pipeline(cc_payment_csv)

        assert result.manifest is not None
        by_cat = {c.category: c.total_amount for c in result.manifest.top_categories}
        assert by_cat == {
            TransactionCategory.SHOPPING: Decimal("2000.00"),
            TransactionCategory.DINING: Decimal("500.00"),
        }

    def test_cc_payment_marked_transfer(
        self, run_pipeline: PipelineRunner, cc_payment_csv: Path
    ) -> None:
        """Asserts explicit CREDIT_CARD_PAYMENT classification and exclusion flag on CC row."""
        result = run_pipeline(cc_payment_csv)

        cc_idx = next(
            i for i, tx in enumerate(result.categorized) if "CC PAYMENT" in tx.description
        )
        cc_match = result.transfer_matches[cc_idx]
        assert cc_match.transfer_type == TransferType.CREDIT_CARD_PAYMENT
        assert cc_match.should_exclude is True

    @pytest.mark.parametrize(
        ("card_accounts_linked", "expected_exclude", "expected_expenses"),
        [
            (True, True, Decimal("0.00")),
            (False, False, Decimal("2500.00")),
        ],
    )
    def test_cc_payment_with_no_card_purchases(
        self,
        run_pipeline: PipelineRunner,
        tmp_path: Path,
        card_accounts_linked: bool,
        expected_exclude: bool,
        expected_expenses: Decimal,
    ) -> None:
        """Ensures CC bill payment is retained when card statements are not linked."""
        bank_only_csv = _write_csv(
            tmp_path,
            f"cc_only_{card_accounts_linked}.csv",
            """
Date,Description,Amount,Account
2024-04-15,CC PAYMENT HDFC CREDIT CARD,-2500.00,Savings
""",
        )
        result = run_pipeline(bank_only_csv, card_accounts_linked=card_accounts_linked)

        assert len(result.transfer_matches) == 1
        assert result.transfer_matches[0].transfer_type == TransferType.CREDIT_CARD_PAYMENT
        assert result.transfer_matches[0].should_exclude is expected_exclude
        if expected_exclude:
            assert result.manifest is None
        else:
            assert result.manifest is not None
            assert result.manifest.total_expenses == expected_expenses

    def test_cc_payment_refund_not_double_offset(
        self, run_pipeline: PipelineRunner, tmp_path: Path
    ) -> None:
        """Verifies a card merchant refund offsets the card purchase, not the excluded CC bill."""
        csv_path = _write_csv(
            tmp_path,
            "cc_with_refund.csv",
            """
Date,Description,Amount,Account
2024-04-01,POS DEBIT VISA AMZN MKTP US,-2000.00,CreditCard
2024-04-05,POS DEBIT VISA SWIGGY ORDER,-500.00,CreditCard
2024-04-10,REFUND AMZN MKTP US,500.00,CreditCard
2024-04-15,CC PAYMENT HDFC CREDIT CARD,-2500.00,Savings
""",
        )
        result = run_pipeline(csv_path)

        assert len(result.refund_matches) == 1
        assert result.refund_matches[0].is_offset is True
        assert result.manifest is not None
        assert result.manifest.total_expenses == Decimal("2000.00")


class TestSingleMonthStatement:
    """Verify graceful single-month metrics, zero spurious MoM trends, and valid insights."""

    def test_single_month_produces_valid_metrics(
        self, run_pipeline: PipelineRunner, single_month_csv: Path
    ) -> None:
        """Single April 2024 statement yields one MonthlyMetrics entry and usable manifest."""
        result = run_pipeline(single_month_csv)

        assert len(result.monthly_metrics) == 1
        assert result.monthly_metrics[0].year == 2024
        assert result.monthly_metrics[0].month == 4
        assert result.manifest is not None
        assert result.manifest.is_usable is True

    def test_single_month_no_mom_movers(
        self, run_pipeline: PipelineRunner, single_month_csv: Path
    ) -> None:
        """Prevents spurious month-over-month movers when only one calendar month exists."""
        result = run_pipeline(single_month_csv)

        assert result.manifest is not None
        assert result.manifest.mom_movers == []

    def test_single_month_no_trend_insights(
        self, run_pipeline: PipelineRunner, single_month_csv: Path
    ) -> None:
        """Verifies MoMGrowthRule and MoMDeclineRule emit no growth/decline trend text."""
        result = run_pipeline(single_month_csv)

        assert all(
            "grew" not in ins.message and "fell" not in ins.message for ins in result.insights
        )

    def test_single_month_valid_insights(
        self, run_pipeline: PipelineRunner, single_month_csv: Path
    ) -> None:
        """Verifies non-trend rules still generate meaningful INFO/WARNING insights."""
        result = run_pipeline(single_month_csv)

        assert len(result.insights) >= 1
        assert any(
            ins.severity in (InsightSeverity.INFO, InsightSeverity.WARNING)
            for ins in result.insights
        )

    def test_single_month_manifest_period(
        self, run_pipeline: PipelineRunner, single_month_csv: Path
    ) -> None:
        """Verifies derived period_start and period_end span the full April 2024 calendar month."""
        result = run_pipeline(single_month_csv)

        assert result.manifest is not None
        assert result.manifest.period_start == date(2024, 4, 1)
        assert result.manifest.period_end == date(2024, 4, 30)

    def test_single_month_has_partial_month_flag(
        self, run_pipeline: PipelineRunner, tmp_path: Path
    ) -> None:
        """Detects partial month coverage when explicit period boundaries start mid-month."""
        partial_csv = _write_csv(
            tmp_path,
            "partial_april.csv",
            """
Date,Description,Amount,Account
2024-04-15,POS DEBIT VISA AMZN MKTP US,-1500.00,Savings
2024-04-20,UPI/P2M/123456789012/swiggy@ybl/Order,-450.00,Savings
""",
        )
        result = run_pipeline(
            partial_csv,
            period_start=date(2024, 4, 15),
            period_end=date(2024, 4, 30),
        )

        assert result.manifest is not None
        assert result.manifest.has_partial_months is True

    @pytest.mark.slow
    def test_single_month_pipeline_completes_fast(
        self, run_pipeline: PipelineRunner, single_month_csv: Path
    ) -> None:
        """Smoke check ensuring the 10-row single-month pipeline finishes in under 200ms."""
        start = time.perf_counter()
        result = run_pipeline(single_month_csv)
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        assert result.manifest is not None
        assert elapsed_ms < 200.0, f"Single-month pipeline took {elapsed_ms:.1f}ms (budget: 200ms)"


def test_negative_net_cashflow_emits_critical_insight(
    run_pipeline: PipelineRunner, tmp_path: Path
) -> None:
    """Verifies deficit spending (expenses > income) triggers NetCashflowRule CRITICAL alert."""
    deficit_csv = _write_csv(
        tmp_path,
        "deficit_month.csv",
        """
Date,Description,Amount,Account
2024-04-01,NEFT CR:HDFC0001234 SALARY CREDIT,10000.00,Savings
2024-04-10,POS DEBIT VISA AMZN MKTP US,-15000.00,Savings
""",
    )
    result = run_pipeline(deficit_csv)

    critical_insights = [ins for ins in result.insights if ins.severity == InsightSeverity.CRITICAL]
    assert len(critical_insights) == 1
    assert "more than you earned" in critical_insights[0].message


def test_all_zero_amounts_graceful(run_pipeline: PipelineRunner, tmp_path: Path) -> None:
    """Prevents division-by-zero crashes when malformed exports produce all 0.00 amounts."""
    zero_csv = _write_csv(
        tmp_path,
        "all_zero.csv",
        """
Date,Description,Amount,Account
2024-04-01,POS DEBIT VISA AMZN MKTP US,0.00,Savings
2024-04-05,UPI/P2M/123456789012/swiggy@ybl/Order,0.00,Savings
2024-04-10,NEFT CR:HDFC0001234 SALARY CREDIT,0.00,Savings
""",
    )
    result = run_pipeline(zero_csv)

    assert len(result.parse_result.transactions) == 3
    assert result.manifest is not None
    assert result.manifest.is_usable is False
    assert result.insights == []
