"""Unit tests for the canonical legal & regulatory disclaimers registry."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from src.legal import Disclaimer, DisclaimerRegistry, DisclaimerType


class TestDisclaimerRegistry:
    """Verification of completeness, rendering, immutability, and content sanity."""

    def setup_method(self) -> None:
        self.registry = DisclaimerRegistry()

    def test_registry_completeness_for_all_enum_members(self) -> None:
        all_disclaimers = self.registry.all()
        assert len(all_disclaimers) == len(DisclaimerType)
        for idx, disclaimer_type in enumerate(DisclaimerType):
            entry = self.registry.get(disclaimer_type)
            assert entry.disclaimer_type == disclaimer_type
            assert all_disclaimers[idx] == entry

    def test_incomplete_registry_raises_key_error_on_init(self) -> None:
        partial = {
            DisclaimerType.SEBI_REGISTRATION: self.registry.get(DisclaimerType.SEBI_REGISTRATION)
        }
        with pytest.raises(KeyError, match="Missing disclaimers"):
            DisclaimerRegistry(disclaimers=partial)

    def test_get_returns_correct_type(self) -> None:
        disclaimer = self.registry.get(DisclaimerType.SEBI_REGISTRATION)
        assert disclaimer.disclaimer_type == DisclaimerType.SEBI_REGISTRATION
        assert disclaimer.title == "SEBI Registration Status"

    def test_get_unknown_type_raises_key_error(self) -> None:
        with pytest.raises(KeyError, match="No disclaimer registered"):
            self.registry.get("UNKNOWN_TYPE")  # type: ignore[arg-type]

    def test_render_subset_contains_only_requested_disclaimers(self) -> None:
        rendered = self.registry.render(
            [DisclaimerType.SEBI_REGISTRATION, DisclaimerType.MARKET_RISK]
        )
        assert "SEBI Registration Status" in rendered
        assert "Market Risk Warning" in rendered
        assert "\n\n---\n\n" in rendered
        assert "AI Usage Disclosure" not in rendered
        assert "Data Processing and DPDP Act" not in rendered

    def test_render_none_contains_all_seven_disclaimers(self) -> None:
        rendered = self.registry.render(None)
        for disclaimer_type in DisclaimerType:
            d = self.registry.get(disclaimer_type)
            assert d.title in rendered
            assert d.body in rendered
        assert rendered.count("\n\n---\n\n") == len(DisclaimerType) - 1

    def test_render_empty_list_returns_empty_string(self) -> None:
        assert self.registry.render([]) == ""
        assert self.registry.render([], short=True) == ""

    def test_render_short_true_uses_short_forms_only(self) -> None:
        rendered = self.registry.render(short=True)
        for disclaimer_type in DisclaimerType:
            d = self.registry.get(disclaimer_type)
            assert d.short_form in rendered
            assert d.body not in rendered

    def test_footer_single_line_with_all_short_forms(self) -> None:
        footer_text = self.registry.footer()
        assert "\n" not in footer_text
        assert "\r" not in footer_text
        for disclaimer_type in DisclaimerType:
            d = self.registry.get(disclaimer_type)
            assert d.short_form in footer_text

    def test_disclaimer_is_immutable(self) -> None:
        disclaimer = self.registry.get(DisclaimerType.SEBI_REGISTRATION)
        with pytest.raises(ValidationError):
            disclaimer.body = "Modified text"
        with pytest.raises(ValidationError):
            disclaimer.version = "2.0.0"

    def test_version_and_effective_date_valid_and_constant(self) -> None:
        for disclaimer in self.registry.all():
            assert isinstance(disclaimer, Disclaimer)
            assert disclaimer.version.strip() != ""
            parts = disclaimer.version.split(".")
            assert len(parts) == 3
            assert all(part.isdigit() for part in parts)
            assert isinstance(disclaimer.effective_date, date)
            assert disclaimer.effective_date == date(2026, 1, 1)

    def test_content_sanity_checks(self) -> None:
        sebi = self.registry.get(DisclaimerType.SEBI_REGISTRATION)
        assert "not registered" in sebi.body.lower()
        assert "SEBI" in sebi.body

        market = self.registry.get(DisclaimerType.MARKET_RISK)
        assert "market risks" in market.body.lower()

        ai = self.registry.get(DisclaimerType.AI_USAGE)
        assert "AI" in ai.body
        assert "LLM" in ai.body

        dpdp = self.registry.get(DisclaimerType.DATA_PROCESSING)
        assert "DPDP" in dpdp.body
        assert "Privacy Notice" in dpdp.body
