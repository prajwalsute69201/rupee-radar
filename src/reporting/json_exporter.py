"""JSON fact-manifest and audit-metadata exporter."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, ClassVar

from src.insights.fact_extractor import FactManifest
from src.insights.narrative_generator import NarrativeResult
from src.legal.disclaimers import DisclaimerRegistry
from src.models.insights import Insight
from src.reporting.base import BaseExporter, ExportFormat, ExportResult
from src.ui.components.privacy_toggle import is_privacy_mode


class JSONExporter(BaseExporter):
    """Exports the audited :class:`FactManifest`, insights, and disclaimers as JSON."""

    format: ClassVar[ExportFormat] = ExportFormat.JSON

    def __init__(self, disclaimers: DisclaimerRegistry | None = None) -> None:
        """Initialize the JSON exporter with an optional :class:`DisclaimerRegistry`."""
        self._disclaimers = disclaimers if disclaimers is not None else DisclaimerRegistry()

    def export(
        self,
        manifest: FactManifest,
        *,
        insights: list[Insight] | None = None,
        narrative: NarrativeResult | None = None,
    ) -> ExportResult:
        """Serialize the manifest, insights, usable narrative, and disclaimers to JSON.

        Note:
            All ``Decimal`` and ``date`` fields are serialized as JSON strings via
            ``model_dump(mode="json")``; ``ensure_ascii=False`` preserves ``₹``.
        """
        if self._is_privacy_blocked(is_privacy_mode):
            return self._privacy_blocked_result()

        payload: dict[str, Any] = {
            "schema_version": "1.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "manifest": manifest.model_dump(mode="json"),
            "insights": [ins.model_dump(mode="json") for ins in (insights or [])],
            "narrative": (
                narrative.model_dump(mode="json")
                if narrative is not None and narrative.is_usable
                else None
            ),
            "disclaimers": [d.model_dump(mode="json") for d in self._disclaimers.all()],
        }

        content = json.dumps(payload, indent=2, ensure_ascii=False)
        return ExportResult(
            format=self.format,
            content=content,
            filename=self._safe_filename("finance_report", "json"),
            size_bytes=len(content.encode("utf-8")),
            is_success=True,
        )
