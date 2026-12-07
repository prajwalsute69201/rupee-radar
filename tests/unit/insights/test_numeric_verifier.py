"""Unit tests for the deterministic numeric guardrail auditor (NumericVerifier)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from src.analytics.rankings import (
    CategoryRanking,
    DistributionStats,
    MerchantRanking,
    MoMMover,
)
from src.insights.fact_extractor import FactManifest
from src.insights.numeric_verifier import (
    NumericVerifier,
    VerificationResult,
)
from src.models.transaction import TransactionCategory

# ---------------------------------------------------------------------------
# Fixture Helpers
# ---------------------------------------------------------------------------


def _create_manifest(
    *,
    total_income: Decimal = Decimal("85000.00"),
    total_expenses: Decimal = Decimal("50000.00"),
    net_cashflow: Decimal = Decimal("35000.00"),
    top_categories: list[CategoryRanking] | None = None,
    top_merchants: list[MerchantRanking] | None = None,
    mom_movers: list[MoMMover] | None = None,
    avg_monthly_expenses: Decimal = Decimal("50000.00"),
) -> FactManifest:
    """Helper to create realistic FactManifest instances for verifier testing."""
    if top_categories is None:
        top_categories = [
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=Decimal("18000.00"),
                transaction_count=12,
                percentage_of_total=36.0,
                rank=1,
                merchant_count=3,
            )
        ]

    if top_merchants is None:
        top_merchants = [
            MerchantRanking(
                merchant="Swiggy",
                category=TransactionCategory.DINING,
                total_amount=Decimal("8400.00"),
                transaction_count=12,
                percentage_of_total=16.8,
                rank=1,
            ),
            MerchantRanking(
                merchant="7-Eleven",
                category=TransactionCategory.GROCERIES,
                total_amount=Decimal("1500.00"),
                transaction_count=3,
                percentage_of_total=3.0,
                rank=2,
            ),
        ]

    if mom_movers is None:
        mom_movers = [
            MoMMover(
                category=TransactionCategory.DINING,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("18000.00"),
                previous_month_total=Decimal("15652.17"),
                absolute_change=Decimal("2347.83"),
                percentage_change=15.0,
                direction="up",
            ),
            MoMMover(
                category=TransactionCategory.TRANSPORT,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("7000.00"),
                previous_month_total=Decimal("5000.00"),
                absolute_change=Decimal("2000.00"),
                percentage_change=40.0,
                direction="up",
            ),
        ]

    distribution = DistributionStats(
        count=15,
        mean=Decimal("2000.00"),
        median=Decimal("1500.00"),
        std=Decimal("800.00"),
        p50=Decimal("1500.00"),
        p90=Decimal("3500.00"),
        p95=Decimal("4000.00"),
        p99=Decimal("4500.00"),
        min=Decimal("200.00"),
        max=Decimal("4500.00"),
        total=total_expenses,
    )

    return FactManifest(
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
        months_covered=1,
        total_income=total_income,
        total_expenses=total_expenses,
        net_cashflow=net_cashflow,
        avg_monthly_expenses=avg_monthly_expenses,
        avg_monthly_income=total_income,
        top_categories=top_categories,
        category_percentages_sum_to_100=True,
        top_merchants=top_merchants,
        unknown_merchant_percentage=5.0,
        mom_movers=mom_movers,
        distribution=distribution,
        merchant_hhi=1200.0,
        hhi_interpretation="competitive",
        recurring_count=2,
        recurring_annualized_total=Decimal("180000.00"),
        recurring_share_of_expenses=20.0,
        has_unknown_merchants=False,
        has_partial_months=False,
        excluded_categories=[],
    )


# ---------------------------------------------------------------------------
# Unit Tests
# ---------------------------------------------------------------------------


def test_direct_match() -> None:
    """Direct match: narrative 'You spent ₹50,000' matches manifest total_expenses=50000."""
    manifest = _create_manifest(total_expenses=Decimal("50000.00"))
    verifier = NumericVerifier()

    result = verifier.verify("You spent ₹50,000 this month.", manifest)
    assert result.is_valid is True
    assert result.total_claims == 1
    assert result.grounded_claims == 1
    assert result.ungrounded_claims == 0
    assert result.score == 1.0
    assert result.failure_reason is None


def test_direct_match_with_formatting() -> None:
    """Direct match with formatting: '₹1,23,456' matches manifest total_expenses=123456."""
    manifest = _create_manifest(total_expenses=Decimal("123456.00"))
    verifier = NumericVerifier()

    result = verifier.verify("Total expenses reached ₹1,23,456 across all categories.", manifest)
    assert result.is_valid is True
    assert result.grounded_claims == 1
    assert result.total_claims == 1


def test_lakh_notation() -> None:
    """Lakh notation: '₹1.8L' matches recurring_annualized_total=180000."""
    manifest = _create_manifest()
    verifier = NumericVerifier()

    result = verifier.verify("Your annual recurring commitments stand at ₹1.8L per year.", manifest)
    assert result.is_valid is True
    assert result.total_claims == 1
    assert result.grounded_claims == 1


def test_derived_percentage() -> None:
    """Derived percentage: '36% of spending' derives 18000 / 50000 * 100 = 36%."""
    # Manifest where DINING total is 18000 and total_expenses is 50000
    manifest = _create_manifest(
        total_expenses=Decimal("50000.00"),
        top_categories=[
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=Decimal("18000.00"),
                transaction_count=12,
                percentage_of_total=36.0,
                rank=1,
                merchant_count=3,
            )
        ],
    )
    verifier = NumericVerifier(allow_derived=True)

    result = verifier.verify("Dining accounts for 36% of spending this month.", manifest)
    assert result.is_valid is True
    assert result.total_claims == 1
    assert result.grounded_claims == 1


def test_derived_average() -> None:
    """Derived average: '₹5,000 average' matches avg_monthly_expenses=5000."""
    # Manifest with 3 movers with average of [4000, 5000, 6000] = 5000
    manifest = _create_manifest(
        avg_monthly_expenses=Decimal("5000.00"),
        mom_movers=[
            MoMMover(
                category=TransactionCategory.DINING,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("4000.00"),
                previous_month_total=Decimal("4000.00"),
                absolute_change=Decimal("0.00"),
                direction="none",
            ),
            MoMMover(
                category=TransactionCategory.TRANSPORT,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("5000.00"),
                previous_month_total=Decimal("5000.00"),
                absolute_change=Decimal("0.00"),
                direction="none",
            ),
            MoMMover(
                category=TransactionCategory.GROCERIES,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("6000.00"),
                previous_month_total=Decimal("6000.00"),
                absolute_change=Decimal("0.00"),
                direction="none",
            ),
        ],
    )
    verifier = NumericVerifier(allow_derived=True)

    result = verifier.verify(
        "Your monthly spending was ₹5,000 average across key categories.", manifest
    )
    assert result.is_valid is True
    assert result.total_claims == 1
    assert result.grounded_claims == 1


def test_ungrounded_number() -> None:
    """Ungrounded number: '₹99,999' not in manifest triggers failure with ungrounded_numbers."""
    manifest = _create_manifest()
    verifier = NumericVerifier()

    result = verifier.verify("You spent ₹99,999 on shopping last week.", manifest)
    assert result.is_valid is False
    assert result.total_claims == 1
    assert result.ungrounded_claims == 1
    assert result.failure_reason == "ungrounded_numbers"
    assert len(result.ungrounded_details) == 1
    assert result.ungrounded_details[0].value == Decimal("99999")


def test_misattribution() -> None:
    """Misattribution: 'DINING grew 40%' when DINING=15% and TRANSPORT=40% triggers misattribution."""
    # Manifest has DINING=15% and TRANSPORT=40%
    manifest = _create_manifest(
        mom_movers=[
            MoMMover(
                category=TransactionCategory.DINING,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("18000.00"),
                previous_month_total=Decimal("15652.17"),
                absolute_change=Decimal("2347.83"),
                percentage_change=15.0,
                direction="up",
            ),
            MoMMover(
                category=TransactionCategory.TRANSPORT,
                current_year=2024,
                current_month=2,
                current_month_total=Decimal("7000.00"),
                previous_month_total=Decimal("5000.00"),
                absolute_change=Decimal("2000.00"),
                percentage_change=40.0,
                direction="up",
            ),
        ]
    )
    verifier = NumericVerifier()

    result = verifier.verify("Spending on DINING grew 40% compared to last month.", manifest)
    assert result.is_valid is False
    assert result.failure_reason == "misattribution"
    assert result.ungrounded_claims == 1


def test_date_exclusion() -> None:
    """Date exclusion: 'from January 15' does not extract 15 as a numeric financial claim."""
    manifest = _create_manifest()
    verifier = NumericVerifier()

    claims = verifier.extract_claims(
        "Statement covers spending from January 15 to February 15.", manifest
    )
    # Neither 15 should be extracted
    assert len(claims) == 0

    result = verifier.verify("Statement covers spending from January 15 to February 15.", manifest)
    assert result.is_valid is True
    assert result.total_claims == 0


def test_merchant_name_exclusion() -> None:
    """Merchant name exclusion: '7-Eleven purchase' does not extract 7 as a numeric claim."""
    manifest = _create_manifest()
    verifier = NumericVerifier()

    claims = verifier.extract_claims("You made a 7-Eleven purchase today.", manifest)
    assert len(claims) == 0

    result = verifier.verify("You made a 7-Eleven purchase today.", manifest)
    assert result.is_valid is True
    assert result.total_claims == 0


def test_empty_narrative() -> None:
    """Empty narrative: returns valid result with zero claims and score 1.0."""
    manifest = _create_manifest()
    verifier = NumericVerifier()

    result = verifier.verify("", manifest)
    assert isinstance(result, VerificationResult)
    assert result.is_valid is True
    assert result.total_claims == 0
    assert result.grounded_claims == 0
    assert result.ungrounded_claims == 0
    assert result.score == 1.0
    assert result.failure_reason is None


def test_no_numbers() -> None:
    """Narrative with no numbers returns valid result with score 1.0."""
    manifest = _create_manifest()
    verifier = NumericVerifier()

    result = verifier.verify(
        "Your discretionary spending was concentrated heavily across online food delivery.",
        manifest,
    )
    assert result.is_valid is True
    assert result.total_claims == 0
    assert result.score == 1.0
    assert result.failure_reason is None


def test_rounding_tolerance() -> None:
    """Rounding tolerance: 37% vs manifest 36.5% (~1.37% diff) is rejected at 0.01 and accepted at 0.02."""
    manifest = _create_manifest(
        top_categories=[
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=Decimal("18250.00"),
                transaction_count=12,
                percentage_of_total=36.5,
                rank=1,
                merchant_count=3,
            )
        ]
    )

    # 1. Strict tolerance (1% / 0.01): diff is 1.37% > 1%, rejected
    strict_verifier = NumericVerifier(rounding_tolerance=0.01)
    strict_res = strict_verifier.verify("Spending on Dining reached 37% of expenses.", manifest)
    assert strict_res.is_valid is False

    # 2. Accommodating tolerance (2% / 0.02): diff is 1.37% <= 2%, accepted
    lenient_verifier = NumericVerifier(rounding_tolerance=0.02)
    lenient_res = lenient_verifier.verify("Spending on Dining reached 37% of expenses.", manifest)
    assert lenient_res.is_valid is True


def test_currency_symbol_variants() -> None:
    """Currency symbol variants: 'Rs. 18,000' and 'INR 18000' both normalize to 18000 currency."""
    manifest = _create_manifest(
        top_categories=[
            CategoryRanking(
                category=TransactionCategory.DINING,
                total_amount=Decimal("18000.00"),
                transaction_count=12,
                percentage_of_total=36.0,
                rank=1,
                merchant_count=3,
            )
        ]
    )
    verifier = NumericVerifier()

    claims_rs = verifier.extract_claims("You spent Rs. 18,000 on Dining.")
    assert len(claims_rs) == 1
    assert claims_rs[0].value == Decimal("18000")
    assert claims_rs[0].unit == "currency"

    claims_inr = verifier.extract_claims("You spent INR 18000 on Dining.")
    assert len(claims_inr) == 1
    assert claims_inr[0].value == Decimal("18000")
    assert claims_inr[0].unit == "currency"

    assert verifier.verify("You spent Rs. 18,000 on Dining.", manifest).is_valid is True
    assert verifier.verify("You spent INR 18000 on Dining.", manifest).is_valid is True


def test_multipliers_and_counts() -> None:
    """Multipliers and counts: extracts 10x and 12 transactions properly."""
    verifier = NumericVerifier()

    claims = verifier.extract_claims("Orders grew 10x across 12 transactions.")
    assert len(claims) == 2

    assert claims[0].raw_text == "10x"
    assert claims[0].value == Decimal("10")
    assert claims[0].unit == "multiplier"

    assert claims[1].raw_text == "12 transactions"
    assert claims[1].value == Decimal("12")
    assert claims[1].unit == "count"


def test_number_words() -> None:
    """Number words: extracts 'three' and 'twelve' as count units."""
    verifier = NumericVerifier()

    claims = verifier.extract_claims("You visited three merchants across twelve orders.")
    assert len(claims) == 2

    assert claims[0].raw_text == "three"
    assert claims[0].value == Decimal("3")
    assert claims[0].unit == "count"

    assert claims[1].raw_text == "twelve"
    assert claims[1].value == Decimal("12")
    assert claims[1].unit == "count"
