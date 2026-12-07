"""Reusable UI components for the RupeeRadar Streamlit application."""

from __future__ import annotations

from .charts import ChartConfig, ChartsComponent, ChartType
from .insights_card import (
    InsightsCard,
    InsightsCardConfig,
    InsightSource,
    RenderedInsight,
)
from .metrics_cards import KPICard, KPICards, KPIConfig
from .privacy_toggle import (
    PrivacyMode,
    PrivacyToggle,
    is_privacy_mode,
    mask_amount,
    mask_date,
    mask_merchant,
    reset_privacy_mode,
    set_privacy_mode,
)
from .recurring_panel import (
    RecurringAction,
    RecurringGroup,
    RecurringPanel,
    RecurringPanelConfig,
)
from .transaction_table import EditResult, TransactionTable, TransactionTableConfig
from .upload_widget import UploadResult, UploadStatus, UploadWidget

__all__ = [
    "ChartConfig",
    "ChartType",
    "ChartsComponent",
    "EditResult",
    "InsightSource",
    "InsightsCard",
    "InsightsCardConfig",
    "KPICard",
    "KPICards",
    "KPIConfig",
    "PrivacyMode",
    "PrivacyToggle",
    "RecurringAction",
    "RecurringGroup",
    "RecurringPanel",
    "RecurringPanelConfig",
    "RenderedInsight",
    "TransactionTable",
    "TransactionTableConfig",
    "UploadResult",
    "UploadStatus",
    "UploadWidget",
    "is_privacy_mode",
    "mask_amount",
    "mask_date",
    "mask_merchant",
    "reset_privacy_mode",
    "set_privacy_mode",
]
