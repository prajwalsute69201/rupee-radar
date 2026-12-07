"""Display-layer privacy masking switch and pure formatting helpers for Streamlit.

Provides a session-scoped toggle (``st.session_state["privacy_mode"]``) and
pure masking helpers (``mask_amount``, ``mask_merchant``, ``mask_date``) so
users can screen-share or capture screenshots without revealing sensitive
rupee figures, merchant names, or transaction dates.

Security Boundary Note
----------------------
This module is strictly a **UI display feature**, not a cryptographic or
data-redaction boundary. Underlying ``Transaction`` objects and session state
remain intact in memory so toggling privacy mode off restores full analytics.
Actual DPDP Act 2023 PII protection for logs and external LLM calls is handled
by :class:`~src.security.pii_scrubber.PIIScrubber` (Task 7.1) and
:class:`~src.security.ephemeral_manager.EphemeralManager` (Task 7.2).

Persistence Policy
------------------
Privacy mode is intentionally **session-scoped only** (never written to disk,
cookies, or ``localStorage``) and resets to ``OFF`` on browser reload so users
never develop false confidence from stale persisted toggle state.

Component Integration Contracts (Tasks 8.3-8.7)
-----------------------------------------------
- **KPI Cards (Task 8.3, ``metrics_cards.py``):** Mask both ``value`` and
  ``delta`` via ``mask_amount(..., masked=is_privacy_mode())``.
- **Charts (Task 8.4, ``charts.py``):** Replace hover ``customdata`` with
  ``mask_amount`` and axis/bar labels with ``"•••"``. **Critical:** Also set
  bar/slice numeric magnitudes to a constant (e.g. ``1``) in privacy mode;
  masking hover text while leaving bar lengths proportional leaks relative
  spending ratios.
- **Transaction Table (Task 8.5, ``transaction_table.py``):** In privacy mode,
  display ``"•••••"`` for amounts and redacted descriptions in a masked view
  DataFrame, while keeping diff-and-save bound to the unmasked baseline
  DataFrame so edits never overwrite real values with mask bullets.
- **Recurring Panel (Task 8.6, ``recurring_panel.py``):** Route annual/monthly
  amounts through ``mask_amount``, merchant names through ``mask_merchant``,
  and ``next_expected_date`` through ``mask_date``.
- **Insights Card (Task 8.7, ``insights_card.py``):** When privacy mode is
  active, hide template insights and AI narratives entirely and show
  ``st.info("Insights are hidden in privacy mode. Toggle off to view.")``
  rather than attempting fragile regex replacement inside prose.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from enum import StrEnum

import streamlit as st

from src.cleaners.currency import format_inr, parse_inr

_MASKED_AMOUNT = "₹\u2022\u2022\u2022\u2022\u2022"
_MASKED_MERCHANT = "\u2022\u2022\u2022\u2022\u2022"
_MASKED_DATE = "\u2022\u2022 \u2022\u2022\u2022 \u2022\u2022\u2022\u2022"
_SESSION_KEY = "privacy_mode"


class PrivacyMode(StrEnum):
    """Binary privacy masking state (partial masking is deferred)."""

    OFF = "off"
    ON = "on"


def is_privacy_mode() -> bool:
    """Return ``True`` if privacy mode is active in the current session."""
    return bool(st.session_state.get(_SESSION_KEY, False))


def set_privacy_mode(enabled: bool) -> None:
    """Set the session-scoped privacy mode flag explicitly."""
    st.session_state[_SESSION_KEY] = bool(enabled)


def reset_privacy_mode() -> None:
    """Clear the session-scoped privacy mode flag (no-op if absent)."""
    st.session_state.pop(_SESSION_KEY, None)


def mask_amount(value: Decimal | str, *, masked: bool = True) -> str:
    """Format a rupee amount via :func:`format_inr`, or return ``₹•••••`` when masked."""
    if masked:
        return _MASKED_AMOUNT
    decimal_value = value if isinstance(value, Decimal) else parse_inr(value)
    return format_inr(decimal_value, include_symbol=True, paisa=False)


def mask_merchant(name: str | None, *, masked: bool = True) -> str:
    """Mask a merchant name as ``•••••`` when enabled, leaving ``None`` as ``Unknown``."""
    if name is None:
        return "Unknown"
    if masked:
        return _MASKED_MERCHANT
    return name or "Unknown"


def mask_date(d: date, *, masked: bool = True) -> str:
    """Format a date as ``DD Mon YYYY``, or return ``•• ••• ••••`` when masked."""
    if masked:
        return _MASKED_DATE
    return d.strftime("%d %b %Y")


class PrivacyToggle:
    """Stateless UI component rendering the global ``privacy_mode`` toggle."""

    def __init__(self) -> None:
        """Initialize the stateless privacy toggle component."""

    def render(self, *, location: str = "sidebar") -> None:
        """Render the ``Privacy mode`` switch in the sidebar or main area.

        Note:
            ``st.toggle(..., key="privacy_mode", value=False)`` uses ``value=False``
            as the initial default when the key is absent; if ``"privacy_mode"``
            already exists in ``st.session_state``, Streamlit preserves the
            session-state boolean across reruns.

        Args:
            location: Placement container—``"sidebar"`` (default) or ``"main"``.
        """
        context = st.sidebar if location == "sidebar" else nullcontext()
        with context:
            st.toggle(
                "Privacy mode",
                key=_SESSION_KEY,
                help=(
                    "Mask all amounts, merchant names, and dates on the dashboard. "
                    "Use this when screen-sharing or taking screenshots. "
                    "Display-only — your data is not changed."
                ),
                value=False,
            )
            if is_privacy_mode():
                st.caption(":material/visibility_off: Values are masked for display.")
