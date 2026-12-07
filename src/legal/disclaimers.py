"""Canonical, versioned legal and informational disclaimers for RupeeRadar.

Provides programmatic access to India-specific regulatory and informational
disclosures so CLI views, generated reports, and API responses embed uniform,
audited disclaimer text without hardcoding strings downstream.

.. important::
   These disclaimer texts are informational drafts engineered for compliance
   alignment (SEBI IA/RA boundaries, RBI FREE-AI transparency expectations, and
   DPDP Act 2023 Section 5 notice pointers). They do not constitute legal advice
   and must be reviewed by qualified legal counsel before production deployment.

Integration Contract
--------------------
Downstream surfaces consume :class:`DisclaimerRegistry` rather than
hardcoding disclaimer strings::

    registry = DisclaimerRegistry()

    # In CLI output:
    print(registry.render(short=True))

    # In generated report footer:
    report += "\\n\\n" + registry.render(
        [DisclaimerType.SEBI_REGISTRATION, DisclaimerType.MARKET_RISK]
    )

    # In API response metadata:
    response["disclaimers"] = [d.model_dump(mode="json") for d in registry.all()]

Surface Requirements:
    - ``AI_USAGE`` must appear wherever LLM-generated narrative (Task 6.3) is
      displayed.
    - ``SEBI_REGISTRATION`` and ``NO_PERSONALIZED_ADVICE`` must appear wherever
      category rankings, spending analysis, or projections are shown.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from enum import StrEnum
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict


class DisclaimerType(StrEnum):
    """Categories of canonical regulatory and informational disclaimers."""

    SEBI_REGISTRATION = "sebi_registration"
    MARKET_RISK = "market_risk"
    NO_PERSONALIZED_ADVICE = "no_personalized_advice"
    AI_USAGE = "ai_usage"
    DATA_PROCESSING = "data_processing"
    ACCURACY = "accuracy"
    RECURRING_PROJECTIONS = "recurring_projections"


class Disclaimer(BaseModel):
    """An immutable, versioned legal/informational disclaimer entry.

    Updating any legal wording requires publishing a new ``version`` and
    maintainer-specified ``effective_date`` in code; disclaimers are frozen at
    runtime to guarantee audit consistency.
    """

    model_config = ConfigDict(frozen=True)

    disclaimer_type: DisclaimerType
    version: str
    effective_date: date
    title: str
    body: str
    short_form: str


# Fixed maintainer-controlled effective date (never computed with datetime.now()).
_BUILTIN_EFFECTIVE_DATE = date(2026, 1, 1)
_BUILTIN_VERSION = "1.0.0"

_BUILTIN_DISCLAIMERS: tuple[Disclaimer, ...] = (
    Disclaimer(
        disclaimer_type=DisclaimerType.SEBI_REGISTRATION,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="SEBI Registration Status",
        body=(
            "This tool is not registered with the Securities and Exchange Board of India "
            "(SEBI) as an Investment Adviser under the SEBI (Investment Advisers) "
            "Regulations, 2013, or as a Research Analyst under the SEBI (Research "
            "Analysts) Regulations, 2014. Nothing produced by this tool constitutes a "
            "research report or personalized investment advice. The tool does not receive "
            "consideration for investment advice and does not claim expertise, "
            "authorization, or supervision that would come with SEBI registration."
        ),
        short_form="Not SEBI-registered. Not investment advice.",
    ),
    Disclaimer(
        disclaimer_type=DisclaimerType.MARKET_RISK,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="Market Risk Warning",
        body=(
            "Investments in the securities market are subject to market risks. Read all "
            "related documents carefully before investing. Past performance is not "
            "indicative of future results. Market-linked products can lose value."
        ),
        short_form="Investments are subject to market risks.",
    ),
    Disclaimer(
        disclaimer_type=DisclaimerType.NO_PERSONALIZED_ADVICE,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="Educational and Informational Purpose Only",
        body=(
            "All content, analysis, and projections produced by this tool are for general "
            "informational and educational purposes only. They do not take into account "
            "your individual financial situation, objectives, tax status, or risk "
            "tolerance, and are not suitable as personalized financial, investment, tax, "
            "or legal advice. Consult a SEBI-registered Investment Adviser, a qualified "
            "Chartered Accountant, or another licensed professional before making "
            "significant financial decisions."
        ),
        short_form="Educational use only. Not personalized advice.",
    ),
    Disclaimer(
        disclaimer_type=DisclaimerType.AI_USAGE,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="AI Usage Disclosure",
        body=(
            "This tool uses artificial intelligence (AI) and large language models (LLMs) "
            "for transaction categorization and narrative synthesis. AI-generated output "
            "may contain errors or inaccuracies. All quantitative figures are computed "
            "deterministically by the tool and verified before display; AI is used only to "
            "narrate pre-computed facts. The tool remains responsible for its output "
            "regardless of AI involvement."
        ),
        short_form=(
            "AI is used for categorization and narration. Figures are computed deterministically."
        ),
    ),
    Disclaimer(
        disclaimer_type=DisclaimerType.DATA_PROCESSING,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="Data Processing and DPDP Act",
        body=(
            "This tool processes personal financial data in accordance with the Digital "
            "Personal Data Protection Act, 2023 (DPDP Act) and the DPDP Rules, 2025. "
            "Personal data is collected and processed solely to provide the tool's "
            "services. You have the right to access, correct, and request erasure of your "
            "personal data. Refer to the full Privacy Notice for details on data "
            "categories, purposes, withdrawal of consent, and grievance officer contact."
        ),
        short_form="Processed under DPDP Act 2023. See Privacy Notice.",
    ),
    Disclaimer(
        disclaimer_type=DisclaimerType.ACCURACY,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="Accuracy of Information",
        body=(
            "While this tool strives for accuracy, financial regulations, tax rules, and "
            "product terms change frequently. The tool cannot guarantee that all content "
            "is current or error-free at all times. Verify critical information from "
            "official government or regulatory portals before making decisions. All "
            "projections and estimates are based on historical data and assumptions that "
            "may not reflect future conditions."
        ),
        short_form="Best-effort accuracy. Verify with official sources.",
    ),
    Disclaimer(
        disclaimer_type=DisclaimerType.RECURRING_PROJECTIONS,
        version=_BUILTIN_VERSION,
        effective_date=_BUILTIN_EFFECTIVE_DATE,
        title="Recurring Payment Projections",
        body=(
            "Annualized costs, monthly forecasts, and recurring payment projections are "
            "estimates derived from observed transaction patterns. They are not guarantees "
            "of future charges. Actual billing amounts and dates may vary. Variable "
            "recurring expenses (e.g., utility bills) are projected as ranges, and the "
            "actual amount may fall outside the reported range."
        ),
        short_form="Projections are estimates, not guarantees.",
    ),
)

_RENDER_SEPARATOR = "\n\n---\n\n"


class DisclaimerRegistry:
    """Thread-safe, read-only registry of canonical :class:`Disclaimer` records."""

    def __init__(
        self,
        *,
        disclaimers: Mapping[DisclaimerType, Disclaimer] | None = None,
    ) -> None:
        """Load and validate completeness of all :class:`DisclaimerType` entries.

        Args:
            disclaimers: Optional custom mapping of disclaimers (defaults to the
                built-in canonical set). Every :class:`DisclaimerType` enum
                member must be present.

        Raises:
            KeyError: If any :class:`DisclaimerType` member is missing from the
                registry.
        """
        raw_map: dict[DisclaimerType, Disclaimer] = (
            {d.disclaimer_type: d for d in _BUILTIN_DISCLAIMERS}
            if disclaimers is None
            else dict(disclaimers)
        )
        missing = [dt for dt in DisclaimerType if dt not in raw_map]
        if missing:
            missing_names = ", ".join(dt.value for dt in missing)
            raise KeyError(f"Missing disclaimers for DisclaimerType: {missing_names}")

        self._disclaimers: Mapping[DisclaimerType, Disclaimer] = MappingProxyType(raw_map)

    def get(self, disclaimer_type: DisclaimerType) -> Disclaimer:
        """Return the :class:`Disclaimer` for ``disclaimer_type``.

        Raises:
            KeyError: If ``disclaimer_type`` is not registered.
        """
        try:
            return self._disclaimers[disclaimer_type]
        except KeyError as exc:
            raise KeyError(f"No disclaimer registered for type: {disclaimer_type!r}") from exc

    def all(self) -> list[Disclaimer]:
        """Return all disclaimers in canonical :class:`DisclaimerType` enum order."""
        return [self._disclaimers[dt] for dt in DisclaimerType]

    def render(
        self,
        types: list[DisclaimerType] | None = None,
        *,
        short: bool = False,
    ) -> str:
        """Render the requested disclaimers into a formatted text block.

        Args:
            types: Ordered list of disclaimer types to render. Pass ``None`` to
                render all disclaimers in enum order. An explicit empty list
                ``[]`` means "no disclaimers requested" and returns ``""``.
            short: When ``True``, renders each disclaimer's ``short_form``;
                otherwise renders ``title`` and full ``body``.

        Returns:
            Formatted disclaimer string joined by ``"\\n\\n---\\n\\n"``.
        """
        if types is None:
            selected = self.all()
        elif not types:
            return ""
        else:
            selected = [self.get(dt) for dt in types]

        if short:
            return _RENDER_SEPARATOR.join(d.short_form for d in selected)
        return _RENDER_SEPARATOR.join(f"{d.title}\n{d.body}" for d in selected)

    def footer(self) -> str:
        """Return a single-line concatenation of all ``short_form`` disclaimers.

        Intended for CLI footers (not multi-paragraph prose); callers are
        responsible for line wrapping or truncation to fit terminal width.
        """
        return " | ".join(d.short_form for d in self.all())
