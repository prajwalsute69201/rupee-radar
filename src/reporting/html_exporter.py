"""Self-contained HTML report exporter with strict XSS escaping and inline CSS."""

from __future__ import annotations

import html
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

# Standalone print-friendly stylesheet for exported HTML artifacts (independent
# of Streamlit's src/ui/styles.css).
_EMBEDDED_CSS = """
body {
    font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    color: #1a1a2e;
    background-color: #fafafa;
    max-width: 900px;
    margin: 2rem auto;
    padding: 0 1.25rem;
    line-height: 1.55;
}
header { border-bottom: 2px solid #e5e7eb; padding-bottom: 1rem; margin-bottom: 1.5rem; }
h1 { margin: 0 0 0.25rem 0; font-size: 1.75rem; }
h2 { margin-top: 1.75rem; font-size: 1.2rem; color: #16213e; }
.meta { color: #4a4e69; font-size: 0.9rem; margin: 0; }
table {
    width: 100%;
    border-collapse: collapse;
    background: #ffffff;
    border-radius: 8px;
    overflow: hidden;
    margin: 0.75rem 0 1.25rem 0;
}
th, td {
    text-align: left;
    padding: 0.6rem 0.75rem;
    border-bottom: 1px solid #e5e7eb;
    font-size: 0.92rem;
}
th { background-color: #f3f4f6; font-weight: 600; }
.insight {
    background: #ffffff;
    border-left: 4px solid #2d6a4f;
    padding: 0.75rem 1rem;
    margin-bottom: 0.65rem;
    border-radius: 6px;
}
.insight-WARNING { border-left-color: #b8860b; }
.insight-CRITICAL { border-left-color: #8b0000; }
.narrative {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 8px;
    padding: 1rem 1.25rem;
}
footer {
    margin-top: 2rem;
    padding-top: 1rem;
    border-top: 1px solid #d1d5db;
    font-size: 0.8rem;
    color: #4a4e69;
}
@media print {
    body { background: #ffffff; margin: 0; }
    table, .insight, .narrative { break-inside: avoid; }
}
""".strip()


def _esc(value: object) -> str:
    """Escape any dynamic value for safe HTML interpolation."""
    return html.escape(str(value), quote=True)


class HTMLExporter(BaseExporter):
    """Exports a standalone, zero-JS HTML dashboard report with inline CSS."""

    format: ClassVar[ExportFormat] = ExportFormat.HTML

    def __init__(self, disclaimers: DisclaimerRegistry | None = None) -> None:
        """Initialize the HTML exporter with an optional :class:`DisclaimerRegistry`."""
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
        """Render a self-contained HTML report with all dynamic content escaped.

        Unverified or unusable narratives are omitted with an HTML comment rather
        than failing the entire report export.
        """
        if self._is_privacy_blocked(is_privacy_mode):
            return self._privacy_blocked_result()

        generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        period_str = f"{manifest.period_start:%d %b %Y} \u2013 {manifest.period_end:%d %b %Y}"

        parts: list[str] = [
            "<!DOCTYPE html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            "<title>Personal Finance Report</title>",
            f"<style>{_EMBEDDED_CSS}</style>",
            "</head>",
            "<body>",
            "<header>",
            "<h1>Personal Finance Report</h1>",
            f'<p class="meta">Period: {_esc(period_str)} &middot; Generated: {_esc(generated_at)}</p>',
            "</header>",
            "<section>",
            "<h2>Summary</h2>",
            "<table><thead><tr><th>Metric</th><th>Amount</th></tr></thead><tbody>",
            (
                "<tr><td>Total income</td><td>"
                f"{_esc(format_inr(manifest.total_income, include_symbol=True, paisa=False))}</td></tr>"
            ),
            (
                "<tr><td>Total expenses</td><td>"
                f"{_esc(format_inr(manifest.total_expenses, include_symbol=True, paisa=False))}</td></tr>"
            ),
            (
                "<tr><td>Net cashflow</td><td>"
                f"{_esc(format_inr(manifest.net_cashflow, include_symbol=True, paisa=False))}</td></tr>"
            ),
            (
                "<tr><td>Recurring commitments (annual)</td><td>"
                f"{_esc(format_inr(manifest.recurring_annualized_total, include_symbol=True, paisa=False))}</td></tr>"
            ),
            "</tbody></table>",
            "</section>",
        ]

        if monthly:
            parts.extend(
                [
                    "<section>",
                    "<h2>Monthly Breakdown</h2>",
                    "<table><thead><tr><th>Month</th><th>Income</th><th>Expenses</th><th>Net Cashflow</th></tr></thead><tbody>",
                ]
            )
            for m in monthly:
                month_label = f"{date(m.year, m.month, 1):%b %Y}"
                parts.append(
                    "<tr>"
                    f"<td>{_esc(month_label)}</td>"
                    f"<td>{_esc(format_inr(m.total_income, include_symbol=True, paisa=False))}</td>"
                    f"<td>{_esc(format_inr(m.total_expenses, include_symbol=True, paisa=False))}</td>"
                    f"<td>{_esc(format_inr(m.net_cashflow, include_symbol=True, paisa=False))}</td>"
                    "</tr>"
                )
            parts.extend(["</tbody></table>", "</section>"])

        parts.append("<section><h2>Top Categories</h2>")
        if categories:
            parts.append(
                "<table><thead><tr><th>Rank</th><th>Category</th><th>Amount</th><th>Share</th></tr></thead><tbody>"
            )
            for cat in categories:
                parts.append(
                    "<tr>"
                    f"<td>{_esc(cat.rank)}</td>"
                    f"<td>{_esc(cat.category.value)}</td>"
                    f"<td>{_esc(format_inr(cat.total_amount, include_symbol=True, paisa=False))}</td>"
                    f"<td>{_esc(f'{cat.percentage_of_total:.1f}%')}</td>"
                    "</tr>"
                )
            parts.append("</tbody></table>")
        else:
            parts.append("<p>No category spending recorded.</p>")
        parts.append("</section>")

        parts.append("<section><h2>Top Merchants</h2>")
        if merchants:
            parts.append(
                "<table><thead><tr><th>Rank</th><th>Merchant</th><th>Category</th><th>Amount</th><th>Share</th></tr></thead><tbody>"
            )
            for merch in merchants:
                parts.append(
                    "<tr>"
                    f"<td>{_esc(merch.rank)}</td>"
                    f"<td>{_esc(merch.merchant)}</td>"
                    f"<td>{_esc(merch.category.value)}</td>"
                    f"<td>{_esc(format_inr(merch.total_amount, include_symbol=True, paisa=False))}</td>"
                    f"<td>{_esc(f'{merch.percentage_of_total:.1f}%')}</td>"
                    "</tr>"
                )
            parts.append("</tbody></table>")
        else:
            parts.append("<p>No merchant spending recorded.</p>")
        parts.append("</section>")

        parts.append("<section><h2>Recurring Commitments</h2>")
        if recurring:
            parts.append(
                "<table><thead><tr><th>Merchant</th><th>Category</th><th>Frequency</th>"
                "<th>Annualized</th><th>Monthly Equivalent</th></tr></thead><tbody>"
            )
            for rec in recurring:
                parts.append(
                    "<tr>"
                    f"<td>{_esc(rec.merchant)}</td>"
                    f"<td>{_esc(rec.category.value)}</td>"
                    f"<td>{_esc(rec.frequency.value)}</td>"
                    f"<td>{_esc(format_inr(rec.annualized_amount, include_symbol=True, paisa=False))}</td>"
                    f"<td>{_esc(format_inr(rec.monthly_equivalent, include_symbol=True, paisa=False))}</td>"
                    "</tr>"
                )
            parts.append("</tbody></table>")
        else:
            parts.append("<p>No recurring commitments detected.</p>")
        parts.append("</section>")

        parts.append("<section><h2>Insights</h2>")
        if insights:
            for ins in insights:
                parts.append(
                    f'<div class="insight insight-{_esc(ins.severity.value)}">'
                    f"<strong>[{_esc(ins.severity.value)}] {_esc(ins.title)}:</strong> "
                    f"{_esc(ins.message)}</div>"
                )
        else:
            parts.append("<p>No insights available for this period.</p>")
        parts.append("</section>")

        if narrative is not None:
            if narrative.is_usable and narrative.narrative:
                parts.extend(
                    [
                        '<section class="narrative">',
                        "<h2>Narrative Summary</h2>",
                        f"<p>{_esc(narrative.narrative)}</p>",
                        "</section>",
                    ]
                )
            else:
                parts.append("<!-- Narrative withheld: verification failed -->")

        disclaimer_text = _esc(self._disclaimers.render(short=True)).replace("\n", "<br>")
        parts.extend(
            [
                f"<footer>{disclaimer_text}</footer>",
                "</body>",
                "</html>",
            ]
        )

        content = "\n".join(parts)
        return ExportResult(
            format=self.format,
            content=content,
            filename=self._safe_filename("finance_report", "html"),
            size_bytes=len(content.encode("utf-8")),
            is_success=True,
        )
