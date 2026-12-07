"""Unit tests for the recurring commitments hub component."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import patch

from src.analytics.projections import AnnualProjection
from src.analytics.variance_classifier import VarianceType
from src.models.recurring import Frequency, RecurringTransaction
from src.models.transaction import TransactionCategory
from src.ui.components import (
    RecurringAction,
    RecurringPanel,
    RecurringPanelConfig,
)


def _make_projection(
    *,
    merchant: str = "Netflix",
    category: TransactionCategory = TransactionCategory.ENTERTAINMENT,
    frequency: Frequency = Frequency.MONTHLY,
    variance_type: VarianceType = VarianceType.FIXED,
    annualized_amount: Decimal = Decimal("7788"),
    annualized_min: Decimal | None = None,
    annualized_max: Decimal | None = None,
    confidence: float = 0.92,
) -> AnnualProjection:
    return AnnualProjection(
        merchant=merchant,
        category=category,
        frequency=frequency,
        variance_type=variance_type,
        annualized_amount=annualized_amount,
        annualized_min=annualized_min,
        annualized_max=annualized_max,
        annualized_std=None,
        monthly_equivalent=(annualized_amount / Decimal("12")).quantize(Decimal("0.01")),
        confidence=confidence,
        transaction_ids=["tx-1", "tx-2"],
    )


def _make_recurring_txn(
    *,
    merchant: str = "Netflix",
    category: TransactionCategory = TransactionCategory.ENTERTAINMENT,
    next_expected_date: date | None = date(2026, 1, 15),
) -> RecurringTransaction:
    return RecurringTransaction(
        id="rec-1",
        merchant=merchant,
        category=category,
        amount=Decimal("649.00"),
        frequency=Frequency.MONTHLY,
        start_date=date(2025, 1, 15),
        end_date=None,
        next_expected_date=next_expected_date,
        confidence=0.92,
        transaction_ids=["tx-1", "tx-2"],
    )


class TestRecurringPanel:
    """Grouping, filtering, formatting, and Streamlit interaction tests."""

    def test_build_groups_sorted_by_annualized_total_descending(self) -> None:
        projections = [
            _make_projection(
                merchant="Netflix",
                category=TransactionCategory.ENTERTAINMENT,
                annualized_amount=Decimal("7788"),
            ),
            _make_projection(
                merchant="Spotify",
                category=TransactionCategory.ENTERTAINMENT,
                annualized_amount=Decimal("1428"),
            ),
            _make_projection(
                merchant="Landlord",
                category=TransactionCategory.RENT,
                annualized_amount=Decimal("240000"),
            ),
            _make_projection(
                merchant="BESCOM",
                category=TransactionCategory.UTILITIES,
                annualized_amount=Decimal("18000"),
            ),
            _make_projection(
                merchant="Airtel",
                category=TransactionCategory.UTILITIES,
                annualized_amount=Decimal("6000"),
            ),
        ]

        groups = RecurringPanel().build_groups(projections)

        assert len(groups) == 3
        assert [g.category for g in groups] == [
            TransactionCategory.RENT,
            TransactionCategory.UTILITIES,
            TransactionCategory.ENTERTAINMENT,
        ]
        assert groups[0].group_annualized_total == Decimal("240000")
        assert groups[1].group_annualized_total == Decimal("24000")
        assert groups[2].group_annualized_total == Decimal("9216")

    def test_build_groups_filters_low_confidence_items(self) -> None:
        projections = [
            _make_projection(merchant="HighConf", confidence=0.85),
            _make_projection(merchant="LowConf", confidence=0.30),
        ]
        config = RecurringPanelConfig(min_confidence_for_display=0.5)
        groups = RecurringPanel(config=config).build_groups(projections)

        assert len(groups) == 1
        assert [p.merchant for p in groups[0].items] == ["HighConf"]

    def test_build_groups_truncates_to_max_items_per_group(self) -> None:
        projections = [
            _make_projection(
                merchant=f"Sub-{idx}",
                category=TransactionCategory.ENTERTAINMENT,
                annualized_amount=Decimal(str(1000 + idx)),
            )
            for idx in range(25)
        ]
        config = RecurringPanelConfig(max_items_per_group=20)
        groups = RecurringPanel(config=config).build_groups(projections)

        assert len(groups) == 1
        assert len(groups[0].items) == 20
        assert groups[0].items[0].merchant == "Sub-24"

    def test_empty_input_shows_info_and_returns_empty_dict(self) -> None:
        with (
            patch("src.ui.components.recurring_panel.st.info") as mock_info,
            patch("src.ui.components.recurring_panel.st.metric") as mock_metric,
        ):
            actions = RecurringPanel().render([])

        mock_info.assert_called_once()
        mock_metric.assert_not_called()
        assert actions == {}

    def test_dismiss_button_records_dismiss_action(self) -> None:
        projections = [
            _make_projection(merchant="InsuranceOneOff", annualized_amount=Decimal("10000")),
            _make_projection(merchant="Netflix", annualized_amount=Decimal("7788")),
        ]

        def _fake_button(*_args: Any, **kwargs: Any) -> bool:
            return str(kwargs.get("key", "")).endswith("InsuranceOneOff")

        with (
            patch(
                "src.ui.components.recurring_panel.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.recurring_panel.st.metric"),
            patch(
                "src.ui.components.recurring_panel.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.recurring_panel.st.columns",
                side_effect=lambda *_args, **_kwargs: [nullcontext() for _ in range(4)],
            ),
            patch("src.ui.components.recurring_panel.st.markdown"),
            patch("src.ui.components.recurring_panel.st.caption"),
            patch("src.ui.components.recurring_panel.st.progress"),
            patch("src.ui.components.recurring_panel.st.button", side_effect=_fake_button),
        ):
            actions = RecurringPanel().render(projections)

        assert actions == {"InsuranceOneOff": RecurringAction.DISMISS}

    def test_variable_range_renders_en_dash_indian_bounds(self) -> None:
        proj = _make_projection(
            merchant="BESCOM",
            category=TransactionCategory.UTILITIES,
            variance_type=VarianceType.VARIABLE,
            annualized_amount=Decimal("11200"),
            annualized_min=Decimal("8000"),
            annualized_max=Decimal("14400"),
        )
        markdown_calls: list[str] = []

        with (
            patch(
                "src.ui.components.recurring_panel.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.recurring_panel.st.metric"),
            patch(
                "src.ui.components.recurring_panel.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.recurring_panel.st.columns",
                side_effect=lambda *_args, **_kwargs: [nullcontext() for _ in range(4)],
            ),
            patch(
                "src.ui.components.recurring_panel.st.markdown",
                side_effect=lambda text, **_kwargs: markdown_calls.append(str(text)),
            ),
            patch("src.ui.components.recurring_panel.st.caption"),
            patch("src.ui.components.recurring_panel.st.progress"),
            patch("src.ui.components.recurring_panel.st.button", return_value=False),
        ):
            RecurringPanel().render([proj])

        assert any("₹8,000\u2013₹14,400/yr" in text for text in markdown_calls)

    def test_fixed_projection_renders_single_annual_value_without_en_dash(self) -> None:
        proj = _make_projection(
            merchant="Netflix",
            variance_type=VarianceType.FIXED,
            annualized_amount=Decimal("7788"),
        )
        markdown_calls: list[str] = []

        with (
            patch(
                "src.ui.components.recurring_panel.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.recurring_panel.st.metric"),
            patch(
                "src.ui.components.recurring_panel.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.recurring_panel.st.columns",
                side_effect=lambda *_args, **_kwargs: [nullcontext() for _ in range(4)],
            ),
            patch(
                "src.ui.components.recurring_panel.st.markdown",
                side_effect=lambda text, **_kwargs: markdown_calls.append(str(text)),
            ),
            patch("src.ui.components.recurring_panel.st.caption"),
            patch("src.ui.components.recurring_panel.st.progress"),
            patch("src.ui.components.recurring_panel.st.button", return_value=False),
        ):
            RecurringPanel().render([proj])

        annual_texts = [t for t in markdown_calls if "/yr" in t]
        assert annual_texts == ["₹7,788/yr"]
        assert all("\u2013" not in t for t in annual_texts)

    def test_next_expected_date_caption_rendered_when_provided(self) -> None:
        proj = _make_projection(merchant="Netflix")
        rec_txn = _make_recurring_txn(merchant="Netflix", next_expected_date=date(2026, 1, 15))
        caption_calls: list[str] = []

        with (
            patch(
                "src.ui.components.recurring_panel.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.recurring_panel.st.metric"),
            patch(
                "src.ui.components.recurring_panel.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.recurring_panel.st.columns",
                side_effect=lambda *_args, **_kwargs: [nullcontext() for _ in range(4)],
            ),
            patch("src.ui.components.recurring_panel.st.markdown"),
            patch(
                "src.ui.components.recurring_panel.st.caption",
                side_effect=lambda text, **_kwargs: caption_calls.append(str(text)),
            ),
            patch("src.ui.components.recurring_panel.st.progress"),
            patch("src.ui.components.recurring_panel.st.button", return_value=False),
        ):
            RecurringPanel().render([proj], recurring_transactions=[rec_txn])

        assert any("15 Jan 2026" in text for text in caption_calls)

    def test_irregular_variance_emits_warning_and_renders_total_header(self) -> None:
        projections = [
            _make_projection(
                merchant="IrregularUtility",
                category=TransactionCategory.UTILITIES,
                variance_type=VarianceType.IRREGULAR,
                annualized_amount=Decimal("100000"),
            ),
            _make_projection(
                merchant="Netflix",
                category=TransactionCategory.ENTERTAINMENT,
                variance_type=VarianceType.FIXED,
                annualized_amount=Decimal("23456"),
            ),
        ]

        with (
            patch(
                "src.ui.components.recurring_panel.st.container",
                side_effect=lambda **_kwargs: nullcontext(),
            ),
            patch("src.ui.components.recurring_panel.st.metric") as mock_metric,
            patch(
                "src.ui.components.recurring_panel.st.expander",
                side_effect=lambda *_args, **_kwargs: nullcontext(),
            ),
            patch(
                "src.ui.components.recurring_panel.st.columns",
                side_effect=lambda *_args, **_kwargs: [nullcontext() for _ in range(4)],
            ),
            patch("src.ui.components.recurring_panel.st.markdown"),
            patch("src.ui.components.recurring_panel.st.caption"),
            patch("src.ui.components.recurring_panel.st.warning") as mock_warning,
            patch("src.ui.components.recurring_panel.st.progress"),
            patch("src.ui.components.recurring_panel.st.button", return_value=False),
        ):
            RecurringPanel().render(projections)

        mock_warning.assert_called_once()
        mock_metric.assert_called_once_with(
            "Total recurring commitments (annual)",
            "₹1,23,456",
        )
