"""Base abstractions, result model, and shared privacy guard for report exporters.

Exporters are pure, stateless formatters that return an :class:`ExportResult`
containing the serialized text payload. Writing to disk (``Path.write_text()``)
or triggering browser downloads (``st.download_button``) is strictly the
caller's responsibility.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import date
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from src.ui.components import privacy_toggle
from src.ui.components.privacy_toggle import is_privacy_mode as _default_is_privacy_mode


class ExportFormat(StrEnum):
    """Supported portable export formats."""

    CSV = "csv"
    JSON = "json"
    MARKDOWN = "markdown"
    HTML = "html"


class ExportResult(BaseModel):
    """Immutable export output returned by all :class:`BaseExporter` subclasses."""

    model_config = ConfigDict(frozen=True)

    format: ExportFormat
    content: str
    filename: str
    size_bytes: int
    is_success: bool
    error_message: str | None = None

    @property
    def is_empty(self) -> bool:
        """Return ``True`` when the serialized payload has zero bytes."""
        return self.size_bytes == 0


class BaseExporter(ABC):
    """Abstract base class defining the exporter contract and privacy guard."""

    format: ClassVar[ExportFormat]

    @abstractmethod
    def export(self, *args: Any, **kwargs: Any) -> ExportResult:
        """Serialize analytics data into a portable :class:`ExportResult`."""

    def _safe_filename(self, prefix: str, extension: str) -> str:
        """Generate a suggested filename with an ISO date suffix: ``{prefix}_{YYYY-MM-DD}.{ext}``."""
        clean_ext = extension.lstrip(".")
        return f"{prefix}_{date.today().isoformat()}.{clean_ext}"

    def _is_privacy_blocked(self, local_check: Callable[[], bool]) -> bool:
        """Evaluate privacy mode, honoring patches on either module or privacy_toggle."""
        if local_check is not _default_is_privacy_mode:
            return local_check()
        return privacy_toggle.is_privacy_mode()

    def _privacy_blocked_result(self) -> ExportResult:
        """Return a standardized failure result when privacy mode is active."""
        return ExportResult(
            format=self.format,
            content="",
            filename="",
            size_bytes=0,
            is_success=False,
            error_message="Export disabled in privacy mode. Turn off privacy mode to export.",
        )
