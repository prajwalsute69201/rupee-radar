"""RFC 4180 CSV exporter for cleaned transactions with mandatory PII scrubbing."""

from __future__ import annotations

import csv
import io
from typing import ClassVar

from src.models.transaction import Transaction
from src.reporting.base import BaseExporter, ExportFormat, ExportResult
from src.security.pii_scrubber import PIIScrubber
from src.ui.components.privacy_toggle import is_privacy_mode


class CSVExporter(BaseExporter):
    """Exports cleaned :class:`~src.models.transaction.Transaction` records as CSV."""

    format: ClassVar[ExportFormat] = ExportFormat.CSV

    def __init__(self, scrubber: PIIScrubber | None = None) -> None:
        """Initialize the CSV exporter with an optional :class:`PIIScrubber`."""
        self._scrubber = scrubber if scrubber is not None else PIIScrubber()

    def export(
        self,
        transactions: list[Transaction],
        *,
        scrub_pii: bool = True,
    ) -> ExportResult:
        """Export transactions to RFC 4180 CSV using ISO 8601 dates and signed Decimals.

        CSV output omits currency symbols for clean spreadsheet/accountant ingestion.
        """
        if self._is_privacy_blocked(is_privacy_mode):
            return self._privacy_blocked_result()

        if not transactions:
            return ExportResult(
                format=self.format,
                content="",
                filename="",
                size_bytes=0,
                is_success=False,
                error_message="No transactions to export",
            )

        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(["date", "description", "category", "merchant", "amount", "account"])

        for txn in transactions:
            description = (
                self._scrubber.scrub(txn.description).text if scrub_pii else txn.description
            )
            writer.writerow(
                [
                    txn.date.isoformat(),
                    description,
                    txn.category.value,
                    txn.merchant if txn.merchant is not None else "",
                    str(txn.amount),
                    txn.account if txn.account is not None else "",
                ]
            )

        content = buffer.getvalue()
        return ExportResult(
            format=self.format,
            content=content,
            filename=self._safe_filename("transactions", "csv"),
            size_bytes=len(content.encode("utf-8")),
            is_success=True,
        )
