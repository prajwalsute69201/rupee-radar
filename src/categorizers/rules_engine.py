"""Tier 1 rule and regex categorization engine.

This module loads declarative categorization rules from a YAML configuration file,
validates rule definitions via Pydantic v2, compiles regex and literal patterns at
initialization, and evaluates incoming transaction descriptions in priority order.

Architecture Principles (Tier 1):
1. Deterministic & Fast:
   Zero network dependencies, zero heuristic ML drift. Pre-compiled patterns evaluate
   in microseconds per transaction row.
2. Immutability & Thread-Safety:
   Engine configuration and compiled pattern tuples are frozen at initialization.
   `categorize()` is strictly side-effect-free and safe for concurrent worker threads.
3. Priority Short-Circuiting:
   Rules evaluate in priority-descending order, stopping at the very first match.
   Specific brand definitions (e.g., SWIGGY) fire before generic category keywords.
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.cleaners.narration_cleaner import PaymentChannel
from src.models.transaction import TransactionCategory

logger = logging.getLogger(__name__)


class RuleDefinition(BaseModel):
    """Validated schema for an individual categorization rule in YAML."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(description="Human-readable rule name for auditing and debugging")
    category: TransactionCategory = Field(
        description="Canonical transaction category assigned on match"
    )
    patterns: list[str] = Field(
        min_length=1,
        description="List of keyword or regex patterns to match against description",
    )
    match_type: Literal["literal", "regex", "fuzzy"] = Field(
        default="literal",
        description="Matching strategy: 'literal' (default substring), 'regex', or 'fuzzy'",
    )
    case_sensitive: bool = Field(
        default=False,
        description="Whether pattern matching should respect character casing",
    )
    channels: list[PaymentChannel] | None = Field(
        default=None,
        description="Optional list of payment channels required for this rule to fire",
    )
    min_amount: Decimal | None = Field(
        default=None,
        description="Optional minimum absolute transaction amount threshold",
    )
    max_amount: Decimal | None = Field(
        default=None,
        description="Optional maximum absolute transaction amount threshold",
    )
    priority: int = Field(
        default=0,
        description="Evaluation priority (higher values evaluated first; file order tiebreaker)",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score in [0.0, 1.0] assigned to matches from this rule",
    )
    fuzzy_threshold: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Score threshold for fuzzy matching; only valid when match_type='fuzzy'",
    )

    @model_validator(mode="after")
    def validate_rule(self) -> RuleDefinition:
        """Validate inter-field constraints across amounts, types, and patterns."""
        if self.min_amount is not None and self.max_amount is not None:
            if self.min_amount > self.max_amount:
                raise ValueError(
                    f"min_amount ({self.min_amount}) cannot be greater than max_amount ({self.max_amount}) "
                    f"for rule '{self.name}'."
                )

        if self.fuzzy_threshold is not None and self.match_type != "fuzzy":
            raise ValueError(
                f"fuzzy_threshold is only permitted when match_type='fuzzy' (got '{self.match_type}') "
                f"for rule '{self.name}'."
            )

        if any(not p.strip() for p in self.patterns):
            raise ValueError(f"Rule '{self.name}' contains empty or blank patterns.")

        return self


class CategorizationResult(BaseModel):
    """Immutable classification outcome for an individual transaction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: TransactionCategory = Field(
        description="Assigned canonical transaction expense or income category"
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Classification confidence score from 0.0 (unconfident) to 1.0 (certain)",
    )
    matched_rule: str | None = Field(
        default=None,
        description="Name of the matched rule for auditability, or None if uncategorized",
    )
    tier: int = Field(
        default=1,
        description="Categorization tier (1=Rules Engine, 2=Fuzzy Matcher, 3=LLM Fallback)",
    )

    @property
    def is_confident(self) -> bool:
        """Return True if confidence meets or exceeds standard confidence threshold (0.8)."""
        return self.confidence >= 0.8


class CategoryRuleEngine:
    """Pre-compiled Tier 1 rule and regex engine for transaction categorization.

    Loads declarative YAML rules, validates schemas, pre-compiles regex and literal
    patterns at initialization, and classifies transactions in priority-descending order.
    """

    def __init__(
        self,
        config_path: Path | str,
        *,
        confident_threshold: float = 0.8,
    ) -> None:
        """Initialize engine from a YAML rule configuration file.

        Args:
            config_path: Path to the YAML configuration file.
            confident_threshold: Configurable threshold used for confidence checks.

        Raises:
            FileNotFoundError: If the specified configuration file does not exist.
            ValueError: If YAML syntax is invalid, top-level schema is malformed,
                        or any regex pattern fails compilation.
        """
        self._config_path = Path(config_path)
        self._confident_threshold = confident_threshold

        if not self._config_path.exists():
            raise FileNotFoundError(f"Category configuration file not found: {self._config_path}")

        with self._config_path.open("r", encoding="utf-8") as f:
            try:
                data = yaml.safe_load(f)
            except yaml.YAMLError as exc:
                raise ValueError(f"Failed to parse YAML from {self._config_path}: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(
                f"Invalid YAML config structure in {self._config_path}: expected mapping, got {type(data).__name__}"
            )

        if "version" not in data or not isinstance(data["version"], int):
            raise ValueError(f"Missing or invalid integer 'version' in config {self._config_path}")

        raw_rules = data.get("rules")
        if not isinstance(raw_rules, list):
            raise ValueError(f"Missing or invalid list 'rules' in config {self._config_path}")

        # Parse and validate individual rule models
        parsed_rules: list[RuleDefinition] = [RuleDefinition(**rule) for rule in raw_rules]

        # Stable sort: priority descending; original file order preserved on ties
        sorted_rules = sorted(parsed_rules, key=lambda r: r.priority, reverse=True)

        # Pre-compile pattern objects
        compiled_rules: list[tuple[RuleDefinition, tuple[re.Pattern[str], ...]]] = []
        for rule in sorted_rules:
            if rule.match_type == "fuzzy":
                # Tier 1 does not execute fuzzy matching; fuzzy matching is handled
                # in Tier 2 via Task 2.5 FuzzyMatcher.
                logger.info(
                    "Skipping fuzzy rule '%s' in Tier 1 engine (handled by Tier 2)",
                    rule.name,
                )
                continue

            flags = 0 if rule.case_sensitive else re.IGNORECASE
            patterns_for_rule: list[re.Pattern[str]] = []

            for pat in rule.patterns:
                if rule.match_type == "literal":
                    pattern_str = re.escape(pat)
                    compiled = re.compile(pattern_str, flags)
                elif rule.match_type == "regex":
                    try:
                        compiled = re.compile(pat, flags)
                    except re.error as exc:
                        raise ValueError(
                            f"Rule '{rule.name}' has invalid regex '{pat}': {exc}"
                        ) from exc
                else:
                    raise ValueError(
                        f"Unsupported match_type '{rule.match_type}' in rule '{rule.name}'"
                    )

                patterns_for_rule.append(compiled)

            compiled_rules.append((rule, tuple(patterns_for_rule)))

        # Store as immutable tuple of tuples for thread-safety and zero runtime mutation
        self._compiled_rules: tuple[tuple[RuleDefinition, tuple[re.Pattern[str], ...]], ...] = (
            tuple(compiled_rules)
        )

    @property
    def rule_count(self) -> int:
        """Return total count of compiled Tier 1 rules loaded into the engine."""
        return len(self._compiled_rules)

    @property
    def regex_rule_count(self) -> int:
        """Return count of compiled rules utilizing regular expression matching."""
        return sum(1 for rule, _ in self._compiled_rules if rule.match_type == "regex")

    @property
    def confident_threshold(self) -> float:
        """Return the engine's confidence threshold."""
        return self._confident_threshold

    def categorize(
        self,
        description: str,
        *,
        channel: PaymentChannel | None = None,
        amount: Decimal | None = None,
    ) -> CategorizationResult:
        """Categorize a transaction based on cleaned narration, channel, and amount.

        Evaluation Semantics:
        - Rules are evaluated in priority-descending order (first match wins).
        - Caller must pass the cleaned description (e.g. from `narration_cleaner.py`),
          not raw bank narrations, to avoid false positives on UTRs or VPAs.
        - Case matching is governed by each rule's `case_sensitive` flag via `re.IGNORECASE`.
        - If a rule defines `channels`, matching requires `channel` to be provided and present.
        - If a rule defines `min_amount` or `max_amount`, matching requires `amount` to be
          provided and satisfy `min_amount <= abs(amount) <= max_amount`.

        Args:
            description: Cleaned transaction narration or normalized merchant name.
            channel: Payment rail or settlement channel, if known.
            amount: Signed transaction amount (negative for debit/expense, positive for credit).

        Returns:
            CategorizationResult containing category, confidence score, and matched rule name.
        """
        for rule, compiled_patterns in self._compiled_rules:
            # 1. Channel Filter: If rule specifies channels, channel must match
            if rule.channels is not None:
                if channel is None or channel not in rule.channels:
                    continue

            # 2. Amount Filter: If rule specifies bounds, amount must be present and in range
            if rule.min_amount is not None or rule.max_amount is not None:
                if amount is None:
                    continue
                abs_amount = abs(amount)
                if rule.min_amount is not None and abs_amount < rule.min_amount:
                    continue
                if rule.max_amount is not None and abs_amount > rule.max_amount:
                    continue

            # 3. Pattern Match: Short-circuit on first matching pattern
            matched = False
            for pattern in compiled_patterns:
                if pattern.search(description):
                    matched = True
                    break

            if matched:
                return CategorizationResult(
                    category=rule.category,
                    confidence=rule.confidence,
                    matched_rule=rule.name,
                    tier=1,
                )

        # Fallback if no rule matches
        return CategorizationResult(
            category=TransactionCategory.OTHER,
            confidence=0.0,
            matched_rule=None,
            tier=1,
        )
