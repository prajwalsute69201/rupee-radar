"""Unit tests for the display-layer privacy masking switch and helpers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

from src.ui.components import (
    PrivacyMode,
    PrivacyToggle,
    is_privacy_mode,
    mask_amount,
    mask_date,
    mask_merchant,
    reset_privacy_mode,
    set_privacy_mode,
)


class TestMaskingHelpers:
    """Pure, Streamlit-free unit tests for masking helpers."""

    def test_mask_amount_masked_true(self) -> None:
        assert mask_amount(Decimal("18000"), masked=True) == "₹•••••"

    def test_mask_amount_masked_false_formats_indian_inr(self) -> None:
        assert mask_amount(Decimal("18000"), masked=False) == "₹18,000"
        assert mask_amount(Decimal("123456"), masked=False) == "₹1,23,456"
        assert mask_amount("18000", masked=False) == "₹18,000"

    def test_mask_merchant_masked_true(self) -> None:
        assert mask_merchant("Swiggy", masked=True) == "•••••"

    def test_mask_merchant_none_returns_unknown_even_when_masked(self) -> None:
        assert mask_merchant(None, masked=True) == "Unknown"
        assert mask_merchant(None, masked=False) == "Unknown"
        assert mask_merchant("Swiggy", masked=False) == "Swiggy"

    def test_mask_date_masked_true_and_false(self) -> None:
        sample = date(2026, 1, 15)
        assert mask_date(sample, masked=True) == "•• ••• ••••"
        assert mask_date(sample, masked=False) == "15 Jan 2026"

    def test_privacy_mode_enum_values(self) -> None:
        assert PrivacyMode.OFF.value == "off"
        assert PrivacyMode.ON.value == "on"


class TestPrivacySessionStateAndToggle:
    """Session state helpers and Streamlit toggle rendering tests."""

    def test_session_state_helpers_lifecycle(self) -> None:
        fake_state: dict[str, Any] = {}
        with patch("src.ui.components.privacy_toggle.st.session_state", fake_state):
            assert is_privacy_mode() is False
            set_privacy_mode(True)
            assert is_privacy_mode() is True
            reset_privacy_mode()
            assert is_privacy_mode() is False
            # Second reset on missing key is safe
            reset_privacy_mode()

    def test_toggle_render_sidebar_off(self) -> None:
        fake_state: dict[str, Any] = {}
        mock_sidebar = MagicMock()
        with (
            patch("src.ui.components.privacy_toggle.st.session_state", fake_state),
            patch("src.ui.components.privacy_toggle.st.sidebar", mock_sidebar),
            patch("src.ui.components.privacy_toggle.st.toggle") as mock_toggle,
            patch("src.ui.components.privacy_toggle.st.caption") as mock_caption,
        ):
            PrivacyToggle().render()

        mock_sidebar.__enter__.assert_called_once()
        mock_toggle.assert_called_once()
        assert mock_toggle.call_args.kwargs["key"] == "privacy_mode"
        assert mock_toggle.call_args.kwargs["value"] is False
        mock_caption.assert_not_called()

    def test_toggle_render_shows_caption_when_active(self) -> None:
        fake_state: dict[str, Any] = {"privacy_mode": True}
        mock_sidebar = MagicMock()
        with (
            patch("src.ui.components.privacy_toggle.st.session_state", fake_state),
            patch("src.ui.components.privacy_toggle.st.sidebar", mock_sidebar),
            patch("src.ui.components.privacy_toggle.st.toggle") as mock_toggle,
            patch("src.ui.components.privacy_toggle.st.caption") as mock_caption,
        ):
            PrivacyToggle().render()

        mock_toggle.assert_called_once()
        mock_caption.assert_called_once()
        assert "masked" in str(mock_caption.call_args.args[0]).lower()

    def test_toggle_render_location_main_does_not_enter_sidebar(self) -> None:
        fake_state: dict[str, Any] = {}
        mock_sidebar = MagicMock()
        with (
            patch("src.ui.components.privacy_toggle.st.session_state", fake_state),
            patch("src.ui.components.privacy_toggle.st.sidebar", mock_sidebar),
            patch("src.ui.components.privacy_toggle.st.toggle") as mock_toggle,
            patch("src.ui.components.privacy_toggle.st.caption"),
        ):
            PrivacyToggle().render(location="main")

        mock_sidebar.__enter__.assert_not_called()
        mock_toggle.assert_called_once()

    def test_public_api_exports_available_from_ui_components(self) -> None:
        import src.ui.components as ui_components

        for symbol in (
            "PrivacyToggle",
            "PrivacyMode",
            "mask_amount",
            "mask_merchant",
            "mask_date",
            "is_privacy_mode",
        ):
            assert hasattr(ui_components, symbol)
