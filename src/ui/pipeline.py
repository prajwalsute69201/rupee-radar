"""End-to-end local pipeline orchestrator for the RupeeRadar Streamlit UI.

Connects statement parsing (Tasks 1.3-1.5), narration cleaning & entity
resolution (Tasks 2.3-2.5), multi-tier categorization (Tasks 3.1-3.6),
recurring commitments & projections (Tasks 4.1-4.4), transfer/refund filtering
& metrics/rankings (Tasks 5.1-5.4), fact extraction & grounded insights
(Tasks 6.1-6.4), and PII/ephemeral privacy controls (Tasks 7.1-7.2).
"""

from __future__ import annotations

import io
import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.analytics.cadence_clusterer import CadenceClusterer
from src.analytics.metrics_calculator import MetricsCalculator
from src.analytics.projections import AnnualProjection, ProjectionEngine
from src.analytics.rankings import CategoryRanking, MerchantRanking, RankingsEngine
from src.analytics.recurring_detector import MandateDetector
from src.analytics.refund_offsetter import RefundOffsetter
from src.analytics.transfer_filter import TransferFilter
from src.analytics.variance_classifier import VarianceClassifier
from src.categorizers.dictionary_lookup import DictionaryLookup
from src.categorizers.rules_engine import CategoryRuleEngine
from src.cleaners.narration_cleaner import clean_narration
from src.entity_resolution.resolver import MerchantResolver
from src.insights.fact_extractor import FactExtractor, FactManifest
from src.insights.narrative_generator import NarrativeGenerator, NarrativeResult
from src.insights.numeric_verifier import NumericVerifier, VerificationResult
from src.insights.template_generator import TemplateGenerator
from src.models.insights import Insight
from src.models.metrics import MonthlyMetrics
from src.models.recurring import RecurringTransaction
from src.models.transaction import Transaction, TransactionCategory
from src.parsers.base import ParseResult
from src.parsers.csv_parser import CSVParser
from src.parsers.pdf_parser import PDFParser
from src.parsers.xlsx_parser import XLSXParser
from src.security.ephemeral_manager import EphemeralManager
from src.security.pii_scrubber import PIIScrubber

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "categories.yaml"

SAMPLE_STATEMENT_CSV = """Date,Description,Amount
2025-10-01,NEFT CR-SALARY TECHCORP INDIA,85000.00
2025-10-03,NACH DR UMRN HDFC0000123456789012 LANDLORD RENT,-18000.00
2025-10-05,UPI/P2M/123456789012/swiggy@okaxis/Dinner,-640.00
2025-10-07,UPI/P2M/223456789012/bigbasket@icici/Groceries,-2450.00
2025-10-10,UPI/P2M/323456789012/netflix@ybl/Subscription,-649.00
2025-10-12,BILLPAY BESCOM ELECTRICITY,-1450.00
2025-10-15,UPI/P2M/423456789012/uber@okaxis/Ride,-380.00
2025-10-18,POS AMAZON INDIA,-3200.00
2025-10-20,NEFT TRANSFER TO SELF SAVINGS,-10000.00
2025-10-22,REFUND AMAZON INDIA,800.00
2025-10-25,UPI/P2M/523456789012/swiggy@okaxis/Lunch,-520.00
2025-11-01,NEFT CR-SALARY TECHCORP INDIA,85000.00
2025-11-03,NACH DR UMRN HDFC0000123456789012 LANDLORD RENT,-18000.00
2025-11-06,UPI/P2M/623456789012/swiggy@okaxis/Dinner,-780.00
2025-11-08,UPI/P2M/723456789012/bigbasket@icici/Groceries,-2890.00
2025-11-10,UPI/P2M/823456789012/netflix@ybl/Subscription,-649.00
2025-11-12,BILLPAY BESCOM ELECTRICITY,-1620.00
2025-11-16,UPI/P2M/923456789012/uber@okaxis/Airport,-920.00
2025-11-21,POS ZOMATO ORDER,-690.00
2025-11-25,NEFT TRANSFER TO SELF SAVINGS,-10000.00
2025-12-01,NEFT CR-SALARY TECHCORP INDIA,85000.00
2025-12-03,NACH DR UMRN HDFC0000123456789012 LANDLORD RENT,-18000.00
2025-12-05,UPI/P2M/103456789012/swiggy@okaxis/Dinner,-810.00
2025-12-09,UPI/P2M/113456789012/bigbasket@icici/Groceries,-3100.00
2025-12-10,UPI/P2M/123456789013/netflix@ybl/Subscription,-649.00
2025-12-12,BILLPAY BESCOM ELECTRICITY,-1380.00
2025-12-18,POS APOLLO PHARMACY,-1250.00
2025-12-22,UPI/P2M/133456789012/uber@okaxis/Cab,-450.00
2025-12-26,NEFT TRANSFER TO SELF SAVINGS,-10000.00
"""


class AnalyticsBundle(BaseModel):
    """Complete computed analytics and insights bundle for the active statement."""

    model_config = ConfigDict(frozen=True)

    transactions: list[Transaction]
    clean_transactions: list[Transaction]
    monthly_metrics: list[MonthlyMetrics]
    category_rankings: list[CategoryRanking]
    merchant_rankings: list[MerchantRanking]
    recurring_transactions: list[RecurringTransaction]
    recurring_projections: list[AnnualProjection]
    manifest: FactManifest | None = None
    template_insights: list[Insight] = Field(default_factory=list)
    narrative_result: NarrativeResult | None = None
    verification_result: VerificationResult | None = None
    parse_errors_count: int = 0


def _build_categorizers() -> tuple[CategoryRuleEngine, DictionaryLookup, MerchantResolver]:
    """Instantiate deterministic Tier 1/2 categorizers and entity resolver."""
    rule_engine = CategoryRuleEngine(_CONFIG_PATH)
    dictionary_lookup = DictionaryLookup()
    resolver = MerchantResolver()
    return rule_engine, dictionary_lookup, resolver


def parse_and_enrich_stream(
    file_obj: Any,
    *,
    file_format: str,
    encoding: str | None = None,
) -> tuple[list[Transaction], int]:
    """Parse an uploaded statement stream, resolve entities, categorize, and scrub PII."""
    scrubber = PIIScrubber()
    ephemeral = EphemeralManager(scrubber=scrubber)
    rule_engine, dictionary_lookup, resolver = _build_categorizers()

    file_obj.seek(0)
    if file_format in ("csv", "tsv"):
        csv_parser = CSVParser(encoding=encoding or "utf-8-sig")
        parse_result: ParseResult = csv_parser.parse(file_obj)
    elif file_format == "xlsx":
        parse_result = XLSXParser().parse(file_obj)
    elif file_format == "pdf":
        parse_result = PDFParser().parse(file_obj)
    else:
        raise ValueError(f"Unsupported file format: {file_format}")

    enriched: list[Transaction] = []
    for txn in parse_result.transactions:
        with ephemeral.scope("enrich_txn") as scope:
            scope.store("raw_desc", txn.description)
            narration = clean_narration(txn.description)
            scrubbed = scope.scrub_and_get("raw_desc")

        resolution = resolver.resolve(
            narration.counterparty or narration.cleaned,
            vpa=narration.vpa,
            channel=narration.channel,
        )
        merchant_name = (
            resolution.merchant.value
            if resolution.is_resolved and resolution.merchant is not None
            else (narration.counterparty or txn.merchant)
        )

        # Tier 1 -> Tier 2 -> narration hint -> parser default
        category = txn.category
        t1 = rule_engine.categorize(
            narration.cleaned,
            channel=narration.channel,
            amount=txn.amount,
        )
        if t1.is_confident:
            category = t1.category
        else:
            t2 = dictionary_lookup.lookup(raw=narration.cleaned, vpa=narration.vpa)
            if t2.is_resolved and not t2.is_aggregator and t2.category is not None:
                category = t2.category
            elif narration.category_hint is not None:
                category = narration.category_hint
            elif t1.category != TransactionCategory.OTHER:
                category = t1.category

        # Ensure positive inflows default to INCOME if still OTHER
        if txn.amount > Decimal("0") and category == TransactionCategory.OTHER:
            category = TransactionCategory.INCOME

        enriched.append(
            txn.model_copy(
                update={
                    "description": scrubbed.text or txn.description,
                    "category": category,
                    "merchant": merchant_name,
                }
            )
        )

    return enriched, len(parse_result.errors)


def parse_sample_statement() -> tuple[list[Transaction], int]:
    """Parse the built-in 3-month sample Indian bank statement."""
    buf = io.BytesIO(SAMPLE_STATEMENT_CSV.encode("utf-8"))
    buf.name = "sample_statement.csv"
    return parse_and_enrich_stream(buf, file_format="csv", encoding="utf-8-sig")


def compute_analytics_bundle(
    transactions: list[Transaction],
    *,
    dismissed_recurring: set[str] | None = None,
    parse_errors_count: int = 0,
    generate_ai_narrative: bool = False,
) -> AnalyticsBundle:
    """Run Tasks 4-6 analytics over enriched transactions without mutating inputs."""
    if not transactions:
        return AnalyticsBundle(
            transactions=[],
            clean_transactions=[],
            monthly_metrics=[],
            category_rankings=[],
            merchant_rankings=[],
            recurring_transactions=[],
            recurring_projections=[],
            parse_errors_count=parse_errors_count,
        )

    # Tasks 5.1 & 5.2: Transfer filter + refund offsetter
    non_transfer = TransferFilter().filter_and_clean(transactions)
    offsetter = RefundOffsetter()
    refund_matches = offsetter.offset(non_transfer)
    clean_txns = offsetter.apply_offsets(non_transfer, refund_matches)
    if not clean_txns:
        clean_txns = list(transactions)

    # Task 5.3 & 5.4: Monthly metrics and rankings
    monthly_metrics = MetricsCalculator().calculate_all(clean_txns)
    rankings_engine = RankingsEngine(top_n=10)
    category_rankings = rankings_engine.rank_categories(clean_txns)
    merchant_rankings = rankings_engine.rank_merchants(clean_txns)

    # Tasks 4.1-4.4: Recurring commitments & projections
    detector = MandateDetector()
    signals = [detector.detect(t.description) for t in clean_txns]
    cluster_result = CadenceClusterer().cluster(signals, clean_txns)

    txn_by_id = {t.id: t for t in clean_txns}
    dismissed = dismissed_recurring or set()
    variance_classifier = VarianceClassifier()
    projection_engine = ProjectionEngine()

    recurring_txns: list[RecurringTransaction] = []
    projections: list[AnnualProjection] = []

    for idx, match in enumerate(cluster_result.clusters):
        if match.merchant in dismissed:
            continue
        cluster_txns = [txn_by_id[tid] for tid in match.transaction_ids if tid in txn_by_id]
        if not cluster_txns:
            continue
        amounts = [t.amount for t in cluster_txns]
        profile = variance_classifier.classify(match, amounts)
        primary_cat = cluster_txns[0].category
        typical_amount = profile.suggested_recurring_amount or profile.amount_mean

        rec_txn = RecurringTransaction(
            id=f"rec-{idx + 1}",
            merchant=match.merchant,
            category=primary_cat,
            amount=typical_amount,
            frequency=match.frequency,
            start_date=match.start_date,
            end_date=match.end_date,
            next_expected_date=match.next_expected_date or (match.end_date + timedelta(days=30)),
            confidence=min(match.confidence, profile.confidence) or match.confidence,
            transaction_ids=list(match.transaction_ids),
        )
        proj = projection_engine.project_recurring(rec_txn, profile)
        if proj is not None:
            recurring_txns.append(rec_txn)
            projections.append(proj)

    # Tasks 6.1 & 6.2: Fact manifest + deterministic template insights
    period_start: date = min(t.date for t in clean_txns)
    period_end: date = max(t.date for t in clean_txns)
    manifest: FactManifest | None = None
    template_insights: list[Insight] = []

    if monthly_metrics:
        manifest = FactExtractor().extract(
            monthly=monthly_metrics,
            rankings=rankings_engine,
            transactions=clean_txns,
            recurring_projections=projections,
            period_start=period_start,
            period_end=period_end,
            excluded_categories=[TransactionCategory.TRANSFER, TransactionCategory.SAVINGS],
        )
        template_insights = TemplateGenerator().generate(manifest)

    narrative_result: NarrativeResult | None = None
    verification_result: VerificationResult | None = None
    if generate_ai_narrative and manifest is not None and os.getenv("GEMINI_API_KEY"):
        narrative_result = NarrativeGenerator().synthesize(manifest, template_insights)
        if narrative_result.is_usable and narrative_result.narrative:
            verification_result = NumericVerifier().verify(narrative_result.narrative, manifest)

    return AnalyticsBundle(
        transactions=transactions,
        clean_transactions=clean_txns,
        monthly_metrics=monthly_metrics,
        category_rankings=category_rankings,
        merchant_rankings=merchant_rankings,
        recurring_transactions=recurring_txns,
        recurring_projections=projections,
        manifest=manifest,
        template_insights=template_insights,
        narrative_result=narrative_result,
        verification_result=verification_result,
        parse_errors_count=parse_errors_count,
    )
