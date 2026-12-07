"""Streamlit UI entry point for RupeeRadar Personal Finance Analytics.

Wires all UI components (Tasks 8.2-8.8), the deterministic analytics & insights
pipeline (Tasks 1-6), privacy & legal safeguards (Tasks 7.1-7.3), and portable
report exports (Task 8.9) into a local interactive dashboard.
"""

from __future__ import annotations

import logging
import os
import sys
from decimal import Decimal
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

# Ensure repository root is on sys.path when launched via `streamlit run src/ui/app.py`.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.legal import DisclaimerRegistry  # noqa: E402
from src.reporting import (  # noqa: E402
    CSVExporter,
    HTMLExporter,
    JSONExporter,
    MarkdownExporter,
)
from src.ui.components import (  # noqa: E402
    ChartsComponent,
    InsightsCard,
    KPICard,
    KPICards,
    PrivacyToggle,
    RecurringAction,
    RecurringPanel,
    TransactionTable,
    UploadWidget,
    is_privacy_mode,
    mask_amount,
    mask_date,
    mask_merchant,
)
from src.ui.pipeline import (  # noqa: E402
    AnalyticsBundle,
    compute_analytics_bundle,
    parse_and_enrich_stream,
    parse_sample_statement,
)

logger = logging.getLogger(__name__)


def apply_css(css_path: Path | None = None) -> None:
    """Load and inject ``styles.css`` via ``st.markdown(..., unsafe_allow_html=True)``.

    Args:
        css_path: Optional override path for the stylesheet. Defaults to
            ``styles.css`` adjacent to this module.
    """
    target = css_path if css_path is not None else Path(__file__).parent / "styles.css"
    if not target.exists():
        logger.warning("Custom stylesheet missing at %s; continuing with theme defaults.", target)
        return
    css_content = target.read_text(encoding="utf-8")
    st.markdown(f"<style>{css_content}</style>", unsafe_allow_html=True)


def _render_kpi_section(bundle: AnalyticsBundle) -> None:
    """Render KPI cards from the bundle, honoring privacy mode masking."""
    if bundle.manifest is None:
        st.info("Not enough data to compute summary KPIs.")
        return

    kpi = KPICards()
    previous = bundle.monthly_metrics[-2] if len(bundle.monthly_metrics) >= 2 else None
    cards = kpi.build_cards(bundle.manifest, previous=previous)

    if is_privacy_mode():
        masked_cards = [
            KPICard(
                label=card.label,
                value=mask_amount(Decimal("0"), masked=True),
                delta=mask_amount(Decimal("0"), masked=True) if card.delta is not None else None,
                delta_color="off",
                severity="neutral",
                help_text=None,
            )
            for card in cards
        ]
        kpi.render(masked_cards)
    else:
        kpi.render(cards)


def _render_charts_section(bundle: AnalyticsBundle) -> None:
    """Render interactive charts, substituting constant magnitudes in privacy mode."""
    charts = ChartsComponent()
    if not is_privacy_mode():
        charts.render_all(
            monthly=bundle.monthly_metrics,
            categories=bundle.category_rankings,
            merchants=bundle.merchant_rankings,
        )
        return

    st.info("Charts show masked magnitudes while Privacy Mode is active.")
    col_left, col_right = st.columns([2, 1])
    with col_left:
        if len(bundle.monthly_metrics) >= 2:
            fig_trend = go.Figure()
            x_idx = [f"M{i + 1}" for i in range(len(bundle.monthly_metrics))]
            masked_val = mask_amount(Decimal("0"), masked=True)
            fig_trend.add_trace(
                go.Scatter(
                    x=x_idx,
                    y=[1] * len(bundle.monthly_metrics),
                    name="Expenses",
                    customdata=[[masked_val] for _ in bundle.monthly_metrics],
                    hovertemplate="Expenses: %{customdata[0]}<extra></extra>",
                )
            )
            fig_trend.update_layout(height=charts.config.chart_height, showlegend=False)
            st.plotly_chart(
                fig_trend,
                width="stretch",
                theme="streamlit",
                key="chart-spending-trend",
            )
    with col_right:
        if bundle.category_rankings:
            masked_val = mask_amount(Decimal("0"), masked=True)
            fig_pie = go.Figure(
                go.Pie(
                    labels=["\u2022\u2022\u2022"] * len(bundle.category_rankings),
                    values=[1] * len(bundle.category_rankings),
                    hole=charts.config.donut_hole,
                    customdata=[[masked_val] for _ in bundle.category_rankings],
                    hovertemplate="%{customdata[0]}<extra></extra>",
                    textinfo="none",
                )
            )
            fig_pie.update_layout(height=charts.config.chart_height, showlegend=False)
            st.plotly_chart(
                fig_pie,
                width="stretch",
                theme="streamlit",
                key="chart-category-breakdown",
            )


def _render_exports_section(bundle: AnalyticsBundle, registry: DisclaimerRegistry) -> None:
    """Render portable export download buttons (blocked cleanly in privacy mode)."""
    st.subheader("Exports")
    if is_privacy_mode():
        st.warning("Export disabled in privacy mode. Turn off privacy mode to export.")
        return

    if bundle.manifest is None:
        st.info("Load or upload a statement to enable exports.")
        return

    csv_res = CSVExporter().export(bundle.transactions)
    json_res = JSONExporter(disclaimers=registry).export(
        bundle.manifest,
        insights=bundle.template_insights,
        narrative=bundle.narrative_result,
    )
    md_res = MarkdownExporter(disclaimers=registry).export(
        bundle.manifest,
        monthly=bundle.monthly_metrics,
        categories=bundle.category_rankings,
        merchants=bundle.merchant_rankings,
        recurring=bundle.recurring_projections,
        insights=bundle.template_insights,
        narrative=bundle.narrative_result,
    )
    html_res = HTMLExporter(disclaimers=registry).export(
        bundle.manifest,
        monthly=bundle.monthly_metrics,
        categories=bundle.category_rankings,
        merchants=bundle.merchant_rankings,
        recurring=bundle.recurring_projections,
        insights=bundle.template_insights,
        narrative=bundle.narrative_result,
    )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        if csv_res.is_success:
            st.download_button(
                "Download CSV",
                data=csv_res.content,
                file_name=csv_res.filename,
                mime="text/csv",
                key="export-csv-btn",
            )
    with c2:
        if json_res.is_success:
            st.download_button(
                "Download JSON",
                data=json_res.content,
                file_name=json_res.filename,
                mime="application/json",
                key="export-json-btn",
            )
    with c3:
        if md_res.is_success:
            st.download_button(
                "Download Markdown",
                data=md_res.content,
                file_name=md_res.filename,
                mime="text/markdown",
                key="export-md-btn",
            )
    with c4:
        if html_res.is_success:
            st.download_button(
                "Download HTML",
                data=html_res.content,
                file_name=html_res.filename,
                mime="text/html",
                key="export-html-btn",
            )


def _render_sidebar(registry: DisclaimerRegistry) -> tuple[str, bool]:
    """Render sidebar upload, sample loader, navigation, privacy toggle, and footer."""
    with st.sidebar:
        with st.container(key="sidebar"):
            st.title("RupeeRadar")
            st.caption("Local Indian personal finance intelligence")

            upload_result = UploadWidget(max_size_mb=50).render("Upload bank statement")
            if upload_result is not None and upload_result.is_valid:
                upload_sig = f"{upload_result.file_name}:{upload_result.file_size_bytes}"
                if st.session_state.get("loaded_source_sig") != upload_sig:
                    txns, err_count = parse_and_enrich_stream(
                        upload_result.uploaded_file,
                        file_format=upload_result.detected_format or "csv",
                        encoding=upload_result.encoding,
                    )
                    st.session_state["transactions"] = txns
                    st.session_state["parse_errors_count"] = err_count
                    st.session_state["loaded_source_sig"] = upload_sig
                    st.session_state["dismissed_recurring"] = set()
                    st.session_state.pop("txn-table_df", None)

            if st.button("Load sample 3-month statement", key="load-sample-btn"):
                txns, err_count = parse_sample_statement()
                st.session_state["transactions"] = txns
                st.session_state["parse_errors_count"] = err_count
                st.session_state["loaded_source_sig"] = "sample_statement"
                st.session_state["dismissed_recurring"] = set()
                st.session_state.pop("txn-table_df", None)

            st.divider()
            section = st.radio(
                "Section",
                options=["Overview", "Transactions", "Recurring", "Insights", "Exports"],
                index=0,
                key="sidebar-navigation",
            )

            ai_enabled = False
            if os.getenv("GEMINI_API_KEY"):
                ai_enabled = st.checkbox(
                    "Enable AI narrative (Gemini)",
                    value=False,
                    key="ai-narrative-toggle",
                )

            st.divider()
            PrivacyToggle().render(location="main")
            st.divider()
            st.caption(registry.footer())

    return str(section), ai_enabled


def main() -> None:
    """Configure page metadata, inject CSS, and render the full RupeeRadar app."""
    st.set_page_config(
        page_title="RupeeRadar — Personal Finance Analytics",
        page_icon=":material/account_balance:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    apply_css()

    registry = DisclaimerRegistry()
    section, ai_enabled = _render_sidebar(registry)

    st.title("Dashboard")
    st.caption("Deterministic personal finance analytics for Indian bank statements")

    transactions = st.session_state.get("transactions")
    if not transactions:
        st.info(
            "Upload a CSV, XLSX, or PDF bank statement in the sidebar — or click "
            '"Load sample 3-month statement" to explore the full analytics dashboard.'
        )
        st.divider()
        st.caption(registry.footer())
        return

    dismissed: set[str] = st.session_state.get("dismissed_recurring", set())
    bundle = compute_analytics_bundle(
        transactions,
        dismissed_recurring=dismissed,
        parse_errors_count=int(st.session_state.get("parse_errors_count", 0)),
        generate_ai_narrative=ai_enabled,
    )

    if bundle.parse_errors_count > 0:
        st.warning(f"{bundle.parse_errors_count} malformed rows were skipped during parsing.")

    if section in ("Overview", "Insights"):
        _render_kpi_section(bundle)

    if section == "Overview":
        _render_charts_section(bundle)

    if section in ("Overview", "Insights"):
        if is_privacy_mode():
            st.info("Insights are hidden in privacy mode. Toggle off to view.")
        else:
            InsightsCard().render(
                template_insights=bundle.template_insights,
                narrative_result=bundle.narrative_result,
                verification_result=bundle.verification_result,
                disclaimers=registry,
            )

    if section in ("Overview", "Recurring"):
        st.subheader("Recurring Commitments")
        if is_privacy_mode():
            masked_rows = [
                {
                    "Merchant": mask_merchant(p.merchant, masked=True),
                    "Category": p.category.value,
                    "Annualized": mask_amount(p.annualized_amount, masked=True),
                }
                for p in bundle.recurring_projections
            ]
            if masked_rows:
                st.dataframe(masked_rows, width="stretch", hide_index=True)
            else:
                st.info("No recurring commitments detected yet.")
        else:
            actions = RecurringPanel().render(
                bundle.recurring_projections,
                recurring_transactions=bundle.recurring_transactions,
            )
            if actions:
                for merchant, action in actions.items():
                    if action == RecurringAction.DISMISS:
                        dismissed.add(merchant)
                st.session_state["dismissed_recurring"] = dismissed
                st.rerun()

    if section in ("Overview", "Transactions"):
        st.subheader("Transactions")
        if is_privacy_mode():
            masked_txns = [
                {
                    "Date": mask_date(t.date, masked=True),
                    "Description": "\u2022\u2022\u2022\u2022\u2022",
                    "Category": t.category.value,
                    "Merchant": mask_merchant(t.merchant, masked=True),
                    "Amount": mask_amount(t.amount, masked=True),
                }
                for t in bundle.transactions
            ]
            st.dataframe(masked_txns, width="stretch", hide_index=True)
        else:
            edit_result = TransactionTable().render(bundle.transactions)
            if edit_result is not None and edit_result.is_success and edit_result.changed_count > 0:
                st.session_state["transactions"] = edit_result.updated_transactions
                st.success(f"Updated {edit_result.changed_count} transactions.")
                st.rerun()

    if section in ("Overview", "Exports"):
        _render_exports_section(bundle, registry)

    st.divider()
    st.caption(registry.footer())


if __name__ == "__main__":
    main()
