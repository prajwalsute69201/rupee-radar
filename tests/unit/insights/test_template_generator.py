"""Unit tests for the rule-based deterministic template generator (TemplateGenerator)."""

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
from src.insights.template_generator import (
    ConcentrationRule,
    DistributionOutlierRule,
    GeneratorConfig,
    InsightRule,
    MoMGrowthRule,
    NetCashflowRule,
    PartialMonthRule,
    RecurringShareRule,
    TemplateGenerator,
    TopCategoryRule,
    TopMerchantRule,
    UnknownMerchantRule,
)
from src.models.insights import Insight, InsightSeverity
from src.models.transaction import TransactionCategory


def _create_manifest(
    *,
    total_income: Decimal = Decimal("50000.00"),
    total_expenses: Decimal = Decimal("30000.00"),
    net_cashflow: Decimal = Decimal("20000.00"),
    top_categories: list[CategoryRanking] | None = None,
    top_merchants: list[MerchantRanking] | None = None,
    mom_movers: list[MoMMover] | None = None,
    merchant_hhi: float = 1200.0,
    hhi_interpretation: str = "competitive",
    recurring_share_of_expenses: float = 20.0,
    unknown_merchant_percentage: float = 5.0,
    has_unknown_merchants: bool = False,
    has_partial_months: bool = False,
    distribution: DistributionStats | None = None,
    months_covered: int = 1,
) -> FactManifest:
    """Helper to construct valid FactManifest instances for rule testing."""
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
                percentage_of_total=28.0,
                rank=1,
            )
        ]
    if distribution is None:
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
        months_covered=months_covered,
        total_income=total_income,
        total_expenses=total_expenses,
        net_cashflow=net_cashflow,
        avg_monthly_expenses=total_expenses / Decimal(months_covered),
        avg_monthly_income=total_income / Decimal(months_covered),
        top_categories=top_categories,
        category_percentages_sum_to_100=True,
        top_merchants=top_merchants,
        unknown_merchant_percentage=unknown_merchant_percentage,
        mom_movers=mom_movers or [],
        distribution=distribution,
        merchant_hhi=merchant_hhi,
        hhi_interpretation=hhi_interpretation,
        recurring_count=2,
        recurring_annualized_total=Decimal("24000.00"),
        recurring_share_of_expenses=recurring_share_of_expenses,
        has_unknown_merchants=has_unknown_merchants,
        has_partial_months=has_partial_months,
        excluded_categories=[TransactionCategory.TRANSFER, TransactionCategory.SAVINGS],
    )


class TestTemplateGenerator:
    """Test suite covering deterministic rule evaluation, formatting, and capping."""

    def test_basic_generation(self) -> None:
        """Full manifest generates expected insights categorized by severity."""
        manifest = _create_manifest()
        generator = TemplateGenerator()
        insights = generator.generate(manifest)

        assert len(insights) > 0
        severities = {i.severity for i in insights}
        assert InsightSeverity.INFO in severities

    def test_top_category_rule(self) -> None:
        """TopCategoryRule: percentage 36% with threshold 25% -> 1 insight; percentage 20% -> 0."""
        rule = TopCategoryRule()
        config = GeneratorConfig(top_category_min_percentage=25.0)

        # 36% > 25%
        m_fired = _create_manifest()
        res_fired = rule.evaluate(m_fired, config)
        assert len(res_fired) == 1
        assert "DINING is your largest expense category" in res_fired[0].message
        assert res_fired[0].severity == InsightSeverity.INFO

        # 20% < 25%
        low_cat = CategoryRanking(
            category=TransactionCategory.DINING,
            total_amount=Decimal("6000.00"),
            transaction_count=5,
            percentage_of_total=20.0,
            rank=1,
            merchant_count=1,
        )
        m_suppressed = _create_manifest(top_categories=[low_cat])
        res_suppressed = rule.evaluate(m_suppressed, config)
        assert len(res_suppressed) == 0

    def test_net_cashflow_rule_negative(self) -> None:
        """NetCashflowRule: net_cashflow < 0 -> CRITICAL; net_cashflow > 0 -> INFO with savings rate."""
        rule = NetCashflowRule()
        config = GeneratorConfig()

        # Deficit
        m_def = _create_manifest(
            total_income=Decimal("25000.00"),
            total_expenses=Decimal("30000.00"),
            net_cashflow=Decimal("-5000.00"),
        )
        res_def = rule.evaluate(m_def, config)
        assert len(res_def) == 1
        assert res_def[0].severity == InsightSeverity.CRITICAL
        assert "You spent ₹5,000 more than you earned" in res_def[0].message

        # Surplus
        m_sur = _create_manifest(
            total_income=Decimal("85000.00"),
            total_expenses=Decimal("51000.00"),
            net_cashflow=Decimal("34000.00"),
        )
        res_sur = rule.evaluate(m_sur, config)
        assert len(res_sur) == 1
        assert res_sur[0].severity == InsightSeverity.INFO
        assert "You saved ₹34,000 (40.0% of income)" in res_sur[0].message

    def test_mom_growth_rule(self) -> None:
        """MoMGrowthRule: +40% & +1000 -> 1 insight; +5% -> filtered out; +100 -> filtered out."""
        rule = MoMGrowthRule()
        config = GeneratorConfig(
            mom_mover_min_absolute_change=Decimal("1000"),
            mom_mover_min_percentage_change=20.0,
        )

        # Valid surge: prev = 2500, curr = 3500 -> change = 1000, pct = 40.0%
        valid_mover = MoMMover(
            category=TransactionCategory.DINING,
            current_year=2024,
            current_month=2,
            current_month_total=Decimal("3500.00"),
            previous_month_total=Decimal("2500.00"),
            absolute_change=Decimal("1000.00"),
            percentage_change=40.0,
            direction="up",
        )
        m1 = _create_manifest(mom_movers=[valid_mover])
        assert len(rule.evaluate(m1, config)) == 1

        # Percentage too low (10% < 20%)
        low_pct_mover = MoMMover(
            category=TransactionCategory.DINING,
            current_year=2024,
            current_month=2,
            current_month_total=Decimal("11000.00"),
            previous_month_total=Decimal("10000.00"),
            absolute_change=Decimal("1000.00"),
            percentage_change=10.0,
            direction="up",
        )
        m2 = _create_manifest(mom_movers=[low_pct_mover])
        assert len(rule.evaluate(m2, config)) == 0

        # Absolute change too low (100 < 1000)
        low_abs_mover = MoMMover(
            category=TransactionCategory.DINING,
            current_year=2024,
            current_month=2,
            current_month_total=Decimal("200.00"),
            previous_month_total=Decimal("100.00"),
            absolute_change=Decimal("100.00"),
            percentage_change=100.0,
            direction="up",
        )
        m3 = _create_manifest(mom_movers=[low_abs_mover])
        assert len(rule.evaluate(m3, config)) == 0

    def test_mom_growth_rule_new_category(self) -> None:
        """MoMGrowthRule: percentage_change=None and current=500 -> 'appeared as a new category' insight."""
        rule = MoMGrowthRule()
        config = GeneratorConfig()
        new_mover = MoMMover(
            category=TransactionCategory.DINING,
            current_year=2024,
            current_month=2,
            current_month_total=Decimal("500.00"),
            previous_month_total=Decimal("0.00"),
            absolute_change=Decimal("500.00"),
            percentage_change=None,
            direction="up",
        )
        m = _create_manifest(mom_movers=[new_mover])
        insights = rule.evaluate(m, config)

        assert len(insights) == 1
        assert "DINING appeared as a new category in February (₹500)" in insights[0].message

    def test_concentration_rule(self) -> None:
        """ConcentrationRule: HHI=2800 -> 1 WARNING insight; HHI=1200 -> 0 insights."""
        rule = ConcentrationRule()
        config = GeneratorConfig(concentration_hhi_threshold=2500.0)

        m_high = _create_manifest(merchant_hhi=2800.0)
        res_high = rule.evaluate(m_high, config)
        assert len(res_high) == 1
        assert res_high[0].severity == InsightSeverity.WARNING
        assert "HHI: 2800" in res_high[0].message

        m_low = _create_manifest(merchant_hhi=1200.0)
        assert len(rule.evaluate(m_low, config)) == 0

    def test_recurring_share_rule(self) -> None:
        """RecurringShareRule: 45% -> 1 WARNING insight; 20% -> 0 insights."""
        rule = RecurringShareRule()
        config = GeneratorConfig(recurring_share_warning_threshold=40.0)

        m_warn = _create_manifest(recurring_share_of_expenses=45.0)
        res_warn = rule.evaluate(m_warn, config)
        assert len(res_warn) == 1
        assert res_warn[0].severity == InsightSeverity.WARNING
        assert "45.0% of your expenses" in res_warn[0].message

        m_ok = _create_manifest(recurring_share_of_expenses=20.0)
        assert len(rule.evaluate(m_ok, config)) == 0

    def test_unknown_merchant_rule(self) -> None:
        """UnknownMerchantRule: 20% -> 1 WARNING insight; 5% -> 0."""
        rule = UnknownMerchantRule()
        config = GeneratorConfig(unknown_merchant_warning_threshold=10.0)

        m_warn = _create_manifest(unknown_merchant_percentage=20.0)
        res_warn = rule.evaluate(m_warn, config)
        assert len(res_warn) == 1
        assert res_warn[0].severity == InsightSeverity.WARNING
        assert "20.0% of your spending" in res_warn[0].message

        m_ok = _create_manifest(unknown_merchant_percentage=5.0)
        assert len(rule.evaluate(m_ok, config)) == 0

    def test_per_category_cap(self) -> None:
        """Per-category cap: multiple insights for DINING truncated to max_insights_per_category=2."""

        # Create a mock rule that returns 5 DINING insights of different severities
        class MockDiningRule(InsightRule):
            name = "mock_dining"

            def evaluate(self, manifest: FactManifest, config: GeneratorConfig) -> list[Insight]:
                return [
                    Insight(
                        id="d1",
                        severity=InsightSeverity.INFO,
                        title="D1",
                        message="Msg 1",
                        category=TransactionCategory.DINING,
                        period_start=manifest.period_start,
                        period_end=manifest.period_end,
                    ),
                    Insight(
                        id="d2",
                        severity=InsightSeverity.CRITICAL,
                        title="D2",
                        message="Msg 2",
                        category=TransactionCategory.DINING,
                        period_start=manifest.period_start,
                        period_end=manifest.period_end,
                    ),
                    Insight(
                        id="d3",
                        severity=InsightSeverity.WARNING,
                        title="D3",
                        message="Msg 3",
                        category=TransactionCategory.DINING,
                        period_start=manifest.period_start,
                        period_end=manifest.period_end,
                    ),
                ]

        config = GeneratorConfig(max_insights_per_category=2)
        generator = TemplateGenerator(config=config, rules=[MockDiningRule()])
        insights = generator.generate(_create_manifest())

        # Only top 2 by severity retained: CRITICAL and WARNING (INFO dropped)
        assert len(insights) == 2
        assert [i.severity for i in insights] == [InsightSeverity.CRITICAL, InsightSeverity.WARNING]

    def test_deterministic_ids(self) -> None:
        """Running generate() twice on the same manifest produces identical IDs."""
        manifest = _create_manifest()
        generator = TemplateGenerator()

        run1 = generator.generate(manifest)
        run2 = generator.generate(manifest)

        assert [i.id for i in run1] == [i.id for i in run2]

    def test_empty_manifest(self) -> None:
        """is_usable=False returns empty list."""
        manifest = _create_manifest(total_expenses=Decimal("0.00"))
        assert manifest.is_usable is False

        generator = TemplateGenerator()
        assert generator.generate(manifest) == []

    def test_custom_rules_subset(self) -> None:
        """TemplateGenerator with a custom rules list runs only those rules."""
        generator = TemplateGenerator(rules=[TopMerchantRule()])
        manifest = _create_manifest()
        insights = generator.generate(manifest)

        assert len(insights) == 1
        assert "Your top merchant is Swiggy" in insights[0].message

    def test_sort_order(self) -> None:
        """Insights sort strictly by severity (CRITICAL, then WARNING, then INFO)."""
        manifest = _create_manifest(
            net_cashflow=Decimal("-5000.00"),  # CRITICAL
            merchant_hhi=3000.0,  # WARNING
            recurring_share_of_expenses=50.0,  # WARNING
        )
        generator = TemplateGenerator()
        insights = generator.generate(manifest)

        severities = [i.severity for i in insights]
        # CRITICAL should come before WARNING, which comes before INFO
        crit_indices = [idx for idx, s in enumerate(severities) if s == InsightSeverity.CRITICAL]
        warn_indices = [idx for idx, s in enumerate(severities) if s == InsightSeverity.WARNING]
        info_indices = [idx for idx, s in enumerate(severities) if s == InsightSeverity.INFO]

        if crit_indices and warn_indices:
            assert max(crit_indices) < min(warn_indices)
        if warn_indices and info_indices:
            assert max(warn_indices) < min(info_indices)

    def test_format_inr_usage(self) -> None:
        """Verify message uses format_inr (e.g. ₹18,000) not raw Decimal string (18000.00)."""
        manifest = _create_manifest()
        generator = TemplateGenerator(rules=[TopCategoryRule()])
        insights = generator.generate(manifest)

        assert len(insights) == 1
        assert "₹18,000" in insights[0].message
        assert "18000.00" not in insights[0].message

    def test_distribution_outlier_rule(self) -> None:
        """DistributionOutlierRule: max > 5 * median triggers INFO outlier insight."""
        rule = DistributionOutlierRule()
        config = GeneratorConfig()

        # max = 50,000, median = 5,000 -> 10x
        dist_outlier = DistributionStats(
            count=10,
            mean=Decimal("8000.00"),
            median=Decimal("5000.00"),
            std=Decimal("15000.00"),
            p50=Decimal("5000.00"),
            p90=Decimal("20000.00"),
            p95=Decimal("35000.00"),
            p99=Decimal("48000.00"),
            min=Decimal("500.00"),
            max=Decimal("50000.00"),
            total=Decimal("80000.00"),
        )
        m = _create_manifest(distribution=dist_outlier)
        insights = rule.evaluate(m, config)

        assert len(insights) == 1
        assert (
            "largest transaction (₹50,000) is 10x your median transaction (₹5,000)"
            in insights[0].message
        )

    def test_partial_month_rule(self) -> None:
        """PartialMonthRule: has_partial_months triggers informational alert."""
        rule = PartialMonthRule()
        config = GeneratorConfig()

        m_partial = _create_manifest(has_partial_months=True)
        assert len(rule.evaluate(m_partial, config)) == 1

        m_full = _create_manifest(has_partial_months=False)
        assert len(rule.evaluate(m_full, config)) == 0
