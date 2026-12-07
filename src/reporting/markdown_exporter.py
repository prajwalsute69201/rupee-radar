"""Portable Markdown report exporter with YAML frontmatter and Indian formatting."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import ClassVar

from src.analytics.projections import AnnualProjection
from src.analytics.rankings import CategoryRanking, MerchantRanking
from src.cleaners.currency import format_inr
from src.insights.fact_extractor import FactManifest
from src.insights.narrative_generator import NarrativeResult
from src.legal.disclaimers import DisclaimerRegistry
from src.models.insights import Insight
from src.models.metrics import MonthlyMetrics
from src.reporting.base import BaseExporter, ExportFormat, ExportResult
from src.ui.components.privacy_toggle import is_privacy_mode


class MarkdownExporter(BaseExporter):
    """Exports a human-readable Markdown report with YAML frontmatter."""

    format: ClassVar[ExportFormat] = ExportFormat.MARKDOWN

    def __init__(self, disclaimers: DisclaimerRegistry | None = None) -> None:
        """Initialize the Markdown exporter with an optional :class:`DisclaimerRegistry`."""
        self._disclaimers = disclaimers if disclaimers is not None else DisclaimerRegistry()

    def export(
        self,
        manifest: FactManifest,
        *,
        monthly: list[MonthlyMetrics],
        categories: list[CategoryRanking],
        merchants: list[MerchantRanking],
        recurring: list[AnnualProjection],
        insights: list[Insight],
        narrative: NarrativeResult | None = None,
    ) -> ExportResult:
        """Render a complete Markdown report with Indian currency formatting and disclaimers."""
        if self._is_privacy_blocked(is_privacy_mode):
            return self._privacy_blocked_result()

        generated_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines: list[str] = [
            "---",
            f"period: {manifest.period_start.isoformat()} to {manifest.period_end.isoformat()}",
            f"generated_at: {generated_at}",
            'schema_version: "1.0"',
            "---",
            "",
            "# Personal Finance Report",
            f"**Period:** {manifest.period_start:%d %b %Y} \u2013 {manifest.period_end:%d %b %Y}",
            "",
            "## Summary",
            "| Metric | Amount |",
            "|---|---|",
            f"| Total income | {format_inr(manifest.total_income, include_symbol=True, paisa=False)} |",
            f"| Total expenses | {format_inr(manifest.total_expenses, include_symbol=True, paisa=False)} |",
            f"| Net cashflow | {format_inr(manifest.net_cashflow, include_symbol=True, paisa=False)} |",
            (
                "| Recurring commitments (annual) | "
                f"{format_inr(manifest.recurring_annualized_total, include_symbol=True, paisa=False)} |"
            ),
            "",
        ]

        if monthly:
            lines.extend(
                [
                    "## Monthly Breakdown",
                    "| Month | Income | Expenses | Net Cashflow |",
                    "|---|---|---|---|",
                ]
            )
            for m in monthly:
                month_label = f"{date(m.year, m.month, 1):%b %Y}"
                inc = format_inr(m.total_income, include_symbol=True, paisa=False)
                exp = format_inr(m.total_expenses, include_symbol=True, paisa=False)
                net = format_inr(m.net_cashflow, include_symbol=True, paisa=False)
                lines.append(f"| {month_label} | {inc} | {exp} | {net} |")
            lines.append("")

        lines.append("## Top Categories")
        if categories:
            lines.extend(["| Rank | Category | Amount | Share |", "|---|---|---|---|"])
            for cat in categories:
                amt = format_inr(cat.total_amount, include_symbol=True, paisa=False)
                lines.append(
                    f"| {cat.rank} | {cat.category.value} | {amt} | {cat.percentage_of_total:.1f}% |"
                )
        else:
            lines.append("_No category spending recorded._")
        lines.append("")

        lines.append("## Top Merchants")
        if merchants:
            lines.extend(
                [
                    "| Rank | Merchant | Category | Amount | Share |",
                    "|---|---|---|---|---|",
                ]
            )
            for merch in merchants:
                amt = format_inr(merch.total_amount, include_symbol=True, paisa=False)
                lines.append(
                    f"| {merch.rank} | {merch.merchant} | {merch.category.value} | "
                    f"{amt} | {merch.percentage_of_total:.1f}% |"
                )
        else:
            lines.append("_No merchant spending recorded._")
        lines.append("")

        lines.append("## Recurring Commitments")
        if recurring:
            lines.extend(
                [
                    "| Merchant | Category | Frequency | Annualized | Monthly Equivalent |",
                    "|---|---|---|---|---|",
                ]
            )
            for rec in recurring:
                ann = format_inr(rec.annualized_amount, include_symbol=True, paisa=False)
                mon = format_inr(rec.monthly_equivalent, include_symbol=True, paisa=False)
                lines.append(
                    f"| {rec.merchant} | {rec.category.value} | {rec.frequency.value} | {ann} | {mon} |"
                )
        else:
            lines.append("_No recurring commitments detected._")
        lines.append("")

        lines.append("## Insights")
        if insights:
            for ins in insights:
                lines.append(f"- **[{ins.severity.value}] {ins.title}:** {ins.message}")
        else:
            lines.append("_No insights available for this period._")
        lines.append("")

        if narrative is not None and narrative.is_usable and narrative.narrative:
            lines.extend(["## Narrative Summary", narrative.narrative, ""])

        lines.extend(["---", self._disclaimers.render(short=True)])

        content = "\n".join(lines)
        return ExportResult(
            format=self.format,
            content=content,
            filename=self._safe_filename("finance_report", "md"),
            size_bytes=len(content.encode("utf-8")),
            is_success=True,
        )
