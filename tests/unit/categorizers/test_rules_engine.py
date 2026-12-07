"""Unit tests for Tier 1 CategoryRuleEngine and RuleDefinition schema validation."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from src.categorizers.rules_engine import (
    CategorizationResult,
    CategoryRuleEngine,
    RuleDefinition,
)
from src.cleaners.narration_cleaner import PaymentChannel
from src.models.transaction import TransactionCategory


@pytest.fixture
def sample_rules_yaml(tmp_path: Path) -> Path:
    """Create a minimal, isolated YAML rule configuration fixture for testing."""
    config_file = tmp_path / "test_categories.yaml"
    content = """
version: 1
rules:
  - name: "Low priority generic food"
    category: DINING
    patterns: ["FOOD", "SWIGGY"]
    priority: 0
    confidence: 0.70

  - name: "Swiggy food delivery"
    category: DINING
    patterns: ["SWIGGY", "BUNDL"]
    priority: 10
    confidence: 1.0

  - name: "Restaurant POS only"
    category: DINING
    patterns: ["RESTAURANT", "CAFE"]
    channels: ["POS"]
    priority: 5
    confidence: 0.90

  - name: "High value salary"
    category: INCOME
    patterns: ["SALARY", "PAYROLL"]
    channels: ["NEFT", "RTGS"]
    min_amount: 5000.0
    priority: 10
    confidence: 0.95

  - name: "Micro expense grocery"
    category: GROCERIES
    patterns: ["GROCERY", "KIRANA"]
    max_amount: 500.0
    priority: 5
    confidence: 0.85

  - name: "Regex merchant with digits"
    category: TRANSPORT
    patterns: ["^METRO/LINE_\\\\d+$"]
    match_type: "regex"
    priority: 8
    confidence: 0.95

  - name: "Case sensitive token"
    category: SHOPPING
    patterns: ["ExactBrand"]
    case_sensitive: true
    priority: 5
    confidence: 0.90

  - name: "Fuzzy brand rule"
    category: SHOPPING
    patterns: ["AMAZN"]
    match_type: "fuzzy"
    fuzzy_threshold: 80
    priority: 10
    confidence: 0.80

  - name: "Uncategorized fallback"
    category: OTHER
    patterns: [".*"]
    match_type: "regex"
    priority: -999
    confidence: 0.1
"""
    config_file.write_text(content.strip(), encoding="utf-8")
    return config_file


# ==============================================================================
# RuleDefinition Validation Tests
# ==============================================================================


def test_rule_definition_valid() -> None:
    """Verify that a standard valid rule definition parses without errors."""
    rule = RuleDefinition(
        name="Valid Rule",
        category=TransactionCategory.DINING,
        patterns=["SWIGGY", "ZOMATO"],
        priority=5,
        confidence=0.95,
    )
    assert rule.name == "Valid Rule"
    assert rule.category == TransactionCategory.DINING
    assert rule.match_type == "literal"
    assert rule.confidence == 0.95


def test_rule_definition_invalid_amount_range() -> None:
    """Verify that min_amount > max_amount raises a ValueError."""
    with pytest.raises(ValueError, match=r"min_amount .* cannot be greater than max_amount"):
        RuleDefinition(
            name="Invalid Amount Range",
            category=TransactionCategory.SHOPPING,
            patterns=["STORE"],
            min_amount=Decimal("500.0"),
            max_amount=Decimal("100.0"),
        )


def test_rule_definition_fuzzy_threshold_on_non_fuzzy() -> None:
    """Verify that fuzzy_threshold raises ValueError when match_type != 'fuzzy'."""
    with pytest.raises(
        ValueError, match="fuzzy_threshold is only permitted when match_type='fuzzy'"
    ):
        RuleDefinition(
            name="Invalid Fuzzy Config",
            category=TransactionCategory.SHOPPING,
            patterns=["STORE"],
            match_type="literal",
            fuzzy_threshold=80,
        )


def test_rule_definition_empty_patterns() -> None:
    """Verify that empty patterns list or blank pattern strings raise ValueError."""
    with pytest.raises(ValueError):
        RuleDefinition(
            name="Empty List",
            category=TransactionCategory.OTHER,
            patterns=[],
        )

    with pytest.raises(ValueError, match="empty or blank patterns"):
        RuleDefinition(
            name="Blank String Pattern",
            category=TransactionCategory.OTHER,
            patterns=["   "],
        )


# ==============================================================================
# CategoryRuleEngine Core Matching Tests
# ==============================================================================


def test_basic_literal_match(sample_rules_yaml: Path) -> None:
    """Test basic literal substring matching against cleaned description."""
    engine = CategoryRuleEngine(sample_rules_yaml)
    result = engine.categorize("SWIGGY ORDER 123")

    assert isinstance(result, CategorizationResult)
    assert result.category == TransactionCategory.DINING
    assert result.confidence == 1.0
    assert result.matched_rule == "Swiggy food delivery"
    assert result.tier == 1
    assert result.is_confident is True


def test_priority_ordering(sample_rules_yaml: Path) -> None:
    """Test that higher priority rules fire before lower priority rules matching same token."""
    engine = CategoryRuleEngine(sample_rules_yaml)
    # Both "Swiggy food delivery" (priority 10) and "Low priority generic food" (priority 0)
    # contain "SWIGGY". Priority 10 must win.
    result = engine.categorize("SWIGGY FOOD ORDER")
    assert result.category == TransactionCategory.DINING
    assert result.matched_rule == "Swiggy food delivery"
    assert result.confidence == 1.0


def test_file_order_tiebreaker(tmp_path: Path) -> None:
    """Test that rules with identical priority use original file order as tiebreaker."""
    config_file = tmp_path / "tiebreaker.yaml"
    content = """
version: 1
rules:
  - name: "First rule"
    category: DINING
    patterns: ["CAFE"]
    priority: 5
    confidence: 0.90
  - name: "Second rule"
    category: ENTERTAINMENT
    patterns: ["CAFE"]
    priority: 5
    confidence: 0.85
"""
    config_file.write_text(content.strip(), encoding="utf-8")
    engine = CategoryRuleEngine(config_file)
    result = engine.categorize("VISITED CAFE")
    assert result.matched_rule == "First rule"
    assert result.category == TransactionCategory.DINING


def test_channel_filter(sample_rules_yaml: Path) -> None:
    """Test payment channel filtering behavior."""
    engine = CategoryRuleEngine(sample_rules_yaml)

    # Rule requires channel=["POS"]
    # 1. Matching POS channel
    result_pos = engine.categorize("RESTAURANT VISIT", channel=PaymentChannel.POS)
    assert result_pos.category == TransactionCategory.DINING
    assert result_pos.matched_rule == "Restaurant POS only"

    # 2. Non-matching UPI channel skips "Restaurant POS only", falls to fallback
    result_upi = engine.categorize("RESTAURANT VISIT", channel=PaymentChannel.UPI)
    assert result_upi.matched_rule == "Uncategorized fallback"

    # 3. Unspecified channel (None) skips rule with channels set
    result_none = engine.categorize("RESTAURANT VISIT", channel=None)
    assert result_none.matched_rule == "Uncategorized fallback"


def test_amount_filter(sample_rules_yaml: Path) -> None:
    """Test min_amount and max_amount thresholds on signed transactions."""
    engine = CategoryRuleEngine(sample_rules_yaml)

    # "High value salary" requires channel in [NEFT, RTGS] and min_amount: 5000.0
    # Expense or income: amount checked via abs(amount)
    result_valid_salary = engine.categorize(
        "MONTHLY SALARY CREDIT",
        channel=PaymentChannel.NEFT,
        amount=Decimal("50000.0"),
    )
    assert result_valid_salary.category == TransactionCategory.INCOME
    assert result_valid_salary.matched_rule == "High value salary"

    # Below min_amount: 3000 < 5000 -> skips salary rule, falls back
    result_low_salary = engine.categorize(
        "MONTHLY SALARY CREDIT",
        channel=PaymentChannel.NEFT,
        amount=Decimal("3000.0"),
    )
    assert result_low_salary.matched_rule == "Uncategorized fallback"

    # Negative amount represents debit/expense: abs(-60000) = 60000 >= 5000 -> matches
    result_negative_salary = engine.categorize(
        "SALARY REVERSAL",
        channel=PaymentChannel.NEFT,
        amount=Decimal("-60000.0"),
    )
    assert result_negative_salary.matched_rule == "High value salary"

    # "Micro expense grocery" has max_amount: 500.0
    result_small_grocery = engine.categorize("KIRANA STORE", amount=Decimal("250.0"))
    assert result_small_grocery.category == TransactionCategory.GROCERIES
    assert result_small_grocery.matched_rule == "Micro expense grocery"

    result_large_grocery = engine.categorize("KIRANA STORE", amount=Decimal("1500.0"))
    assert result_large_grocery.matched_rule == "Uncategorized fallback"

    # Rule with amount filter skipped if amount=None
    result_no_amount = engine.categorize("KIRANA STORE", amount=None)
    assert result_no_amount.matched_rule == "Uncategorized fallback"


def test_regex_rule(sample_rules_yaml: Path) -> None:
    """Test regular expression pattern matching and raw regex syntax."""
    engine = CategoryRuleEngine(sample_rules_yaml)

    # Matches pattern: ^METRO/LINE_\\d+$
    result_match = engine.categorize("METRO/LINE_03")
    assert result_match.category == TransactionCategory.TRANSPORT
    assert result_match.matched_rule == "Regex merchant with digits"

    # Non-digit does not match regex
    result_no_match = engine.categorize("METRO/LINE_BLUE")
    assert result_no_match.matched_rule == "Uncategorized fallback"


def test_case_insensitive_default(sample_rules_yaml: Path) -> None:
    """Test that literal patterns default to case-insensitive matching."""
    engine = CategoryRuleEngine(sample_rules_yaml)
    result = engine.categorize("swiggy order")
    assert result.category == TransactionCategory.DINING
    assert result.matched_rule == "Swiggy food delivery"


def test_case_sensitive_rule(sample_rules_yaml: Path) -> None:
    """Test that case_sensitive=True rules respect exact casing."""
    engine = CategoryRuleEngine(sample_rules_yaml)

    # Exact case matches
    result_exact = engine.categorize("Purchase at ExactBrand")
    assert result_exact.category == TransactionCategory.SHOPPING
    assert result_exact.matched_rule == "Case sensitive token"

    # Lowercase does not match
    result_lower = engine.categorize("Purchase at exactbrand")
    assert result_lower.matched_rule == "Uncategorized fallback"


def test_fuzzy_rules_ignored_in_tier1(sample_rules_yaml: Path) -> None:
    """Test that rules with match_type='fuzzy' are ignored by Tier 1 engine."""
    engine = CategoryRuleEngine(sample_rules_yaml)
    # "Fuzzy brand rule" for "AMAZN" should be skipped during Tier 1 compilation
    result = engine.categorize("ORDER AT AMAZN")
    assert result.matched_rule != "Fuzzy brand rule"
    assert result.matched_rule == "Uncategorized fallback"


def test_no_match_without_fallback(tmp_path: Path) -> None:
    """Test that engine returns OTHER with 0.0 confidence when no rule matches."""
    config_file = tmp_path / "no_fallback.yaml"
    content = """
version: 1
rules:
  - name: "Only Swiggy"
    category: DINING
    patterns: ["SWIGGY"]
"""
    config_file.write_text(content.strip(), encoding="utf-8")
    engine = CategoryRuleEngine(config_file)

    result = engine.categorize("UNKNOWN TRANSACTION")
    assert result.category == TransactionCategory.OTHER
    assert result.confidence == 0.0
    assert result.matched_rule is None
    assert result.tier == 1
    assert result.is_confident is False


def test_empty_description_behavior(sample_rules_yaml: Path, tmp_path: Path) -> None:
    """Test empty description matching against regex fallback and empty configs."""
    # When YAML has catch-all ".*", empty string matches ".*"
    engine = CategoryRuleEngine(sample_rules_yaml)
    result = engine.categorize("")
    assert result.category == TransactionCategory.OTHER
    assert result.matched_rule == "Uncategorized fallback"
    assert result.confidence == 0.1

    # When YAML has no fallback rule, empty string returns 0.0 confidence OTHER
    no_fallback_file = tmp_path / "strict.yaml"
    no_fallback_file.write_text(
        "version: 1\nrules:\n  - name: 'Food'\n    category: DINING\n    patterns: ['SWIGGY']\n",
        encoding="utf-8",
    )
    strict_engine = CategoryRuleEngine(no_fallback_file)
    strict_result = strict_engine.categorize("")
    assert strict_result.category == TransactionCategory.OTHER
    assert strict_result.confidence == 0.0
    assert strict_result.matched_rule is None


def test_invalid_regex_raises_error(tmp_path: Path) -> None:
    """Test that a malformed regex pattern raises ValueError at engine construction."""
    invalid_file = tmp_path / "invalid_regex.yaml"
    content = """
version: 1
rules:
  - name: "Malformed regex"
    category: TRANSPORT
    patterns: ["[unclosed_bracket"]
    match_type: "regex"
"""
    invalid_file.write_text(content.strip(), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid regex"):
        CategoryRuleEngine(invalid_file)


def test_invalid_yaml_structure(tmp_path: Path) -> None:
    """Test that invalid top-level YAML configurations raise ValueError."""
    # 1. Non-dict root
    not_dict_file = tmp_path / "not_dict.yaml"
    not_dict_file.write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected mapping"):
        CategoryRuleEngine(not_dict_file)

    # 2. Missing version
    no_version_file = tmp_path / "no_version.yaml"
    no_version_file.write_text("rules: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        CategoryRuleEngine(no_version_file)

    # 3. Missing rules
    no_rules_file = tmp_path / "no_rules.yaml"
    no_rules_file.write_text("version: 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rules"):
        CategoryRuleEngine(no_rules_file)


def test_empty_rules_config(tmp_path: Path) -> None:
    """Test that a valid config with 0 rules loads and categorizes safely."""
    empty_rules_file = tmp_path / "empty_rules.yaml"
    empty_rules_file.write_text("version: 1\nrules: []\n", encoding="utf-8")
    engine = CategoryRuleEngine(empty_rules_file)
    assert engine.rule_count == 0
    assert engine.regex_rule_count == 0

    result = engine.categorize("SWIGGY")
    assert result.category == TransactionCategory.OTHER
    assert result.confidence == 0.0
    assert result.matched_rule is None


def test_file_not_found() -> None:
    """Test that non-existent config path raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        CategoryRuleEngine("non_existent_config.yaml")


# ==============================================================================
# Production Config Integration Test
# ==============================================================================


def test_production_categories_yaml_integration() -> None:
    """Validate loading and executing against the real project config/categories.yaml."""
    prod_config_path = Path("config/categories.yaml")
    assert prod_config_path.exists(), "config/categories.yaml must exist from Task 3.1"

    engine = CategoryRuleEngine(prod_config_path)
    assert engine.rule_count == 39
    assert engine.regex_rule_count == 1  # Uncategorized fallback

    # Sample transaction tests covering different categories
    test_cases: list[
        tuple[str, PaymentChannel | None, Decimal | None, TransactionCategory, str]
    ] = [
        (
            "SWIGGY BANGALORE",
            PaymentChannel.UPI,
            Decimal("-340.0"),
            TransactionCategory.DINING,
            "Swiggy food delivery",
        ),
        (
            "BUNDL TECHNOLOGIES",
            PaymentChannel.UPI,
            Decimal("-450.0"),
            TransactionCategory.DINING,
            "Swiggy food delivery",
        ),
        (
            "ZOMATO LIMITED",
            PaymentChannel.UPI,
            Decimal("-520.0"),
            TransactionCategory.DINING,
            "Zomato food delivery",
        ),
        (
            "BLINKIT QUICK COMMERCE",
            PaymentChannel.UPI,
            Decimal("-680.0"),
            TransactionCategory.GROCERIES,
            "Quick commerce groceries",
        ),
        (
            "UBER INDIA RIDE",
            PaymentChannel.UPI,
            Decimal("-250.0"),
            TransactionCategory.TRANSPORT,
            "Ride hailing and urban mobility",
        ),
        (
            "IOCL PETROL PUMP",
            PaymentChannel.POS,
            Decimal("-2000.0"),
            TransactionCategory.TRANSPORT,
            "Fuel stations",
        ),
        (
            "BESCOM ELECTRICITY BILL",
            PaymentChannel.UPI,
            Decimal("-1450.0"),
            TransactionCategory.UTILITIES,
            "Electricity bill payments",
        ),
        (
            "AMAZON INDIA SELLER",
            PaymentChannel.UPI,
            Decimal("-1299.0"),
            TransactionCategory.SHOPPING,
            "Major e-commerce marketplaces",
        ),
        (
            "NETFLIX STREAMING",
            PaymentChannel.POS,
            Decimal("-649.0"),
            TransactionCategory.ENTERTAINMENT,
            "Streaming subscriptions",
        ),
        (
            "APOLLO PHARMACY",
            PaymentChannel.POS,
            Decimal("-430.0"),
            TransactionCategory.HEALTHCARE,
            "Pharmacies and medicine orders",
        ),
        (
            "NOBROKER RENT",
            PaymentChannel.UPI,
            Decimal("-25000.0"),
            TransactionCategory.RENT,
            "Rental portals and property management",
        ),
        (
            "ZERODHA BROKING",
            PaymentChannel.UPI,
            Decimal("-10000.0"),
            TransactionCategory.SAVINGS,
            "Mutual funds, stock broking, and investments",
        ),
        (
            "SALARY CREDIT ACME CORP",
            PaymentChannel.NEFT,
            Decimal("125000.0"),
            TransactionCategory.INCOME,
            "Corporate salary credit",
        ),
        (
            "INTEREST CREDIT SB",
            PaymentChannel.INTEREST,
            Decimal("450.0"),
            TransactionCategory.INCOME,
            "Bank savings interest credit",
        ),
        (
            "UPI P2P TRANSFER RAJESH",
            PaymentChannel.UPI,
            Decimal("-1000.0"),
            TransactionCategory.TRANSFER,
            "UPI P2P transfer",
        ),
        (
            "SMS CHARGE Q3",
            PaymentChannel.BANK_CHARGE,
            Decimal("-17.70"),
            TransactionCategory.OTHER,
            "Bank fees, taxes, and service charges",
        ),
        (
            "ATM CASH WITHDRAWAL",
            PaymentChannel.ATM,
            Decimal("-5000.0"),
            TransactionCategory.OTHER,
            "ATM cash withdrawals",
        ),
        (
            "RANDOM MYSTERIOUS VENDOR 99",
            PaymentChannel.UPI,
            Decimal("-100.0"),
            TransactionCategory.OTHER,
            "Uncategorized fallback",
        ),
    ]

    for desc, chan, amt, expected_cat, expected_rule in test_cases:
        res = engine.categorize(desc, channel=chan, amount=amt)
        assert res.category == expected_cat, (
            f"Failed category for '{desc}': got {res.category}, expected {expected_cat}"
        )
        assert res.matched_rule == expected_rule, (
            f"Failed rule for '{desc}': got {res.matched_rule}, expected {expected_rule}"
        )
