"""Concrete Excel (.xlsx / .xlsm) financial statement parser.

Extracts tabular rows from Excel workbooks, auto-detects headers and column mappings
using ColumnMapper, and constructs a standardized ParseResult of canonical Transaction objects.

Note on Legacy Files:
    Legacy binary Excel (.xls) files are intentionally not supported because
    the underlying xlrd engine is deprecated for non-xls formats and possesses known
    security vulnerabilities. Users must convert legacy .xls exports to modern .xlsx
    before parsing.
"""

from __future__ import annotations

import datetime
import hashlib
import io
from decimal import InvalidOperation
from pathlib import Path
from typing import IO, Any, ClassVar
from zipfile import BadZipFile

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from src.models.transaction import Transaction, TransactionCategory
from src.parsers.base import BaseParser, ParseError, ParseResult
from src.parsers.csv_parser import DEFAULT_DATE_FORMATS, _parse_amount, _parse_date
from src.parsers.detector import ColumnMapper


class XLSXParser(BaseParser):
    """Concrete parser for modern Microsoft Excel workbooks (.xlsx, .xlsm)."""

    name: ClassVar[str] = "xlsx"
    supported_extensions: ClassVar[frozenset[str]] = frozenset({".xlsx", ".xlsm"})

    def __init__(
        self,
        sheet_name: str | int | None = None,
        header_scan_limit: int = 50,
        data_only: bool = True,
        read_only: bool = False,
        date_formats: list[str] | None = None,
        decimal_separator: str = ".",
        thousands_separator: str = ",",
    ) -> None:
        """Initialize XLSXParser configuration.

        Args:
            sheet_name: Specific sheet name (str), 0-based index (int), or None
                for the active/first worksheet.
            header_scan_limit: Maximum leading rows to pass to the header detector (default: 50).
            data_only: When True, reads cached formula calculation results rather than
                formula definition strings (e.g. "=SUM(B2:B10)"). Note: formulas written
                programmatically without being opened in Excel may return None.
            read_only: When True, enables memory-efficient XML streaming for large files.
                Workbooks must be explicitly closed via wb.close().
            date_formats: Fallback date format list for string date cells.
            decimal_separator: Decimal separator character (default: '.').
            thousands_separator: Thousands grouping separator character (default: ',').
        """
        self.sheet_name = sheet_name
        self.header_scan_limit = header_scan_limit
        self.data_only = data_only
        self.read_only = read_only
        self.date_formats = date_formats or DEFAULT_DATE_FORMATS
        self.decimal_separator = decimal_separator
        self.thousands_separator = thousands_separator
        self.column_mapper = ColumnMapper()

    @classmethod
    def list_sheets(cls, source: Path | IO[bytes]) -> list[str]:
        """Inspect a workbook file or binary stream and list all sheet names.

        Args:
            source: Filesystem Path or readable binary IO[bytes] stream.

        Returns:
            List of sheet name strings.
        """
        wb = openpyxl.load_workbook(source, read_only=True, keep_links=False)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()

    def parse(self, source: Path | IO[str] | IO[bytes]) -> ParseResult:
        """Parse an Excel workbook from a Path or binary stream into a ParseResult.

        Handles:
        - Active sheet auto-discovery or explicit sheet targeting by name/index
        - Conversion of openpyxl date and float types into canonical strings
        - Graceful handling of corrupted/encrypted workbooks
        """
        source_name: str
        file_or_stream: Any
        if isinstance(source, Path):
            source_name = str(source)
            file_or_stream = source
        elif isinstance(source, io.StringIO):
            source_name = getattr(source, "name", "<stream>")
            file_or_stream = io.BytesIO(source.getvalue().encode("latin1"))
        else:
            source_name = getattr(source, "name", "<stream>")
            file_or_stream = source

        # 1. Load workbook with safety wrapper
        try:
            wb = openpyxl.load_workbook(
                file_or_stream,
                data_only=self.data_only,
                read_only=self.read_only,
            )
        except (InvalidFileException, BadZipFile, Exception) as load_err:
            return ParseResult(
                transactions=[],
                errors=[
                    self._make_error(row_number=1, message=f"Cannot open workbook: {load_err}")
                ],
                source=source_name,
            )

        try:
            # 2. Select target worksheet
            ws = self._select_worksheet(wb)
            if isinstance(ws, ParseError):
                return ParseResult(transactions=[], errors=[ws], source=source_name)

            # 3. Extract and normalize rows
            raw_rows = self._extract_rows(ws)
            if not raw_rows:
                return ParseResult(transactions=[], errors=[], source=source_name)

            # 4. Detect schema
            scan_rows = raw_rows[: self.header_scan_limit]
            schema = self.column_mapper.detect_schema(scan_rows)
            if not schema.is_usable:
                header_row_num = schema.header_row_index + 1 if schema.header_row_index >= 0 else 1
                parse_err = self._make_error(
                    row_number=header_row_num,
                    message=f"Unusable schema: missing {schema.missing_required_fields}",
                )
                return ParseResult(transactions=[], errors=[parse_err], source=source_name)

            # 5. Iterate data rows
            transactions: list[Transaction] = []
            errors: list[ParseError] = []

            data_rows = raw_rows[schema.header_row_index + 1 :]
            for offset, row in enumerate(data_rows, start=1):
                row_number = schema.header_row_index + 1 + offset

                row_dict: dict[str, str] = {}
                for col_idx, header_name in enumerate(schema.headers):
                    if header_name in schema.column_mapping:
                        canonical_key = schema.column_mapping[header_name]
                        cell_val = row[col_idx] if col_idx < len(row) else ""
                        row_dict[canonical_key] = cell_val

                # Skip mid-file rows where all mapped values are blank
                if not any(v.strip() for v in row_dict.values()):
                    continue

                result = self._map_row(row_dict, row_number)
                if isinstance(result, Transaction):
                    transactions.append(result)
                else:
                    errors.append(result)

            return ParseResult(transactions=transactions, errors=errors, source=source_name)
        finally:
            wb.close()

    def _select_worksheet(self, wb: openpyxl.Workbook) -> Any | ParseError:
        """Resolve the requested worksheet by name, index, or active fallback."""
        if self.sheet_name is None:
            active_sheet = wb.active
            return active_sheet if active_sheet is not None else wb.worksheets[0]

        if isinstance(self.sheet_name, int):
            try:
                return wb.worksheets[self.sheet_name]
            except IndexError:
                return self._make_error(
                    row_number=1,
                    message=f"Sheet index out of range: {self.sheet_name} (total sheets: {len(wb.worksheets)})",
                )

        try:
            return wb[self.sheet_name]
        except KeyError:
            return self._make_error(
                row_number=1,
                message=f"Sheet not found: {self.sheet_name!r}",
            )

    @staticmethod
    def _extract_rows(ws: Any) -> list[list[str]]:
        """Extract worksheet rows and normalize cell values to standardized strings."""
        extracted: list[list[str]] = []

        for row in ws.iter_rows(values_only=True):
            cell_strings: list[str] = []
            for cell in row:
                if cell is None:
                    cell_strings.append("")
                elif isinstance(cell, (datetime.datetime, datetime.date)):
                    cell_strings.append(cell.strftime("%Y-%m-%d"))
                elif isinstance(cell, float):
                    # Mitigate IEEE 754 precision artifacts (e.g. 1234.5599999999999 -> 1234.56)
                    cell_strings.append(f"{cell:.2f}")
                else:
                    cell_strings.append(str(cell).strip())

            # Skip fully empty rows
            if any(cell_strings):
                extracted.append(cell_strings)

        return extracted

    def _map_row(self, row: dict[str, str], row_number: int) -> Transaction | ParseError:
        """Map canonical dictionary columns of a single row to a Transaction."""
        # 1. Required fields check
        missing = [f for f in ["date", "amount", "description"] if not row.get(f, "").strip()]
        if missing:
            return self._make_error(
                row_number=row_number,
                message=f"Missing required field(s): {', '.join(missing)}",
                raw_data=row,
            )

        # 2. Parse date
        raw_date = row["date"].strip()
        try:
            parsed_date = _parse_date(raw_date, self.date_formats)
        except ValueError:
            return self._make_error(
                row_number=row_number,
                message=f"Unparseable date: {raw_date!r}",
                raw_data=row,
            )

        # 3. Parse amount
        raw_amount = row["amount"].strip()
        try:
            parsed_amount = _parse_amount(
                raw_amount,
                decimal_sep=self.decimal_separator,
                thousands_sep=self.thousands_separator,
            )
        except (ValueError, InvalidOperation):
            return self._make_error(
                row_number=row_number,
                message=f"Unparseable amount: {raw_amount!r}",
                raw_data=row,
            )

        # 4. Description
        desc = row["description"].strip()
        if not desc:
            return self._make_error(
                row_number=row_number,
                message="Description cannot be empty or solely whitespace.",
                raw_data=row,
            )

        # 5. Category (best-effort enrichment)
        raw_category = row.get("category", "").strip()
        category: TransactionCategory
        if raw_category:
            try:
                category = TransactionCategory(raw_category.upper())
            except ValueError:
                category = TransactionCategory.OTHER
        else:
            category = TransactionCategory.OTHER

        # 6. Optional metadata
        merchant = row.get("merchant", "").strip() or None
        account = row.get("account", "").strip() or None
        notes = row.get("notes", "").strip() or None

        # 7. Generate deterministic ID hash
        raw_hash_seed = f"{parsed_date}|{parsed_amount}|{desc}|{row_number}".encode()
        txn_id = hashlib.sha256(raw_hash_seed).hexdigest()[:16]

        # 8. Instantiate Transaction with validation wrapper
        try:
            return Transaction(
                id=txn_id,
                date=parsed_date,
                amount=parsed_amount,
                description=desc,
                category=category,
                merchant=merchant,
                account=account,
                notes=notes,
            )
        except ValidationError as err:
            return self._make_error(
                row_number=row_number,
                message=f"Validation error: {err.errors()[0]['msg']}",
                raw_data=row,
            )
