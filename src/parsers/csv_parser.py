"""Concrete CSV and TSV financial statement parser.

Reads delimited text files, auto-detects delimiters and headers via
ColumnMapper, and produces a standardized ParseResult containing
canonical Transaction objects.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, ClassVar

from pydantic import ValidationError

from src.models.transaction import Transaction, TransactionCategory
from src.parsers.base import BaseParser, ParseError, ParseResult
from src.parsers.detector import ColumnMapper

DEFAULT_DATE_FORMATS: list[str] = [
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%b %d, %Y",
    "%d %b %Y",
]


def _strip_currency(raw: str) -> str:
    """Strip currency symbols ($, €, £, ₹, ¥) and extraneous whitespace from raw string."""
    return re.sub(r"[\$₹€£¥]", "", raw).strip()


def _parse_amount(
    raw: str,
    decimal_sep: str = ".",
    thousands_sep: str = ",",
) -> Decimal:
    """Parse a raw amount string into a signed Decimal.

    Handles:
    - Accounting parentheses for negatives: (1,234.56) -> -1234.56
    - Dr/Cr indicators: "1200.00 Dr" -> -1200.00, "500.00 Cr" -> 500.00
    - Currency symbols: $, €, £, ₹, ¥
    - Custom decimal and thousands grouping separators

    Raises:
        ValueError: If amount is empty or cannot be converted to Decimal.
        InvalidOperation: If Decimal construction fails.
    """
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty amount string.")

    is_negative = False

    # Check for accounting-style parentheses: e.g., (1,234.56)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        is_negative = True
        cleaned = cleaned[1:-1].strip()

    # Check for debit/credit suffix
    if cleaned.lower().endswith("dr"):
        is_negative = True
        cleaned = cleaned[:-2].strip()
    elif cleaned.lower().endswith("cr"):
        cleaned = cleaned[:-2].strip()

    # Strip currency symbols and letters
    cleaned = re.sub(r"[\$₹€£¥A-Za-z]", "", cleaned).strip()

    # Handle explicit leading minus
    if cleaned.startswith("-"):
        is_negative = True
        cleaned = cleaned[1:].strip()
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:].strip()

    # Remove thousands separators and normalize decimal separator
    if thousands_sep:
        cleaned = cleaned.replace(thousands_sep, "")
    if decimal_sep != ".":
        cleaned = cleaned.replace(decimal_sep, ".")

    val = Decimal(cleaned)
    return -abs(val) if is_negative else val


def _parse_date(raw: str, formats: list[str]) -> date:
    """Attempt parsing a date string across an ordered fallback list of strptime formats.

    Raises:
        ValueError: If raw date does not match any format or ISO format.
    """
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty date string.")

    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            pass

    # Fallback to ISO timestamp (e.g., 2024-01-01T10:30:00)
    try:
        return datetime.fromisoformat(cleaned).date()
    except ValueError:
        pass

    raise ValueError(f"Date {raw!r} does not match any recognized format.")


class CSVParser(BaseParser):
    """Concrete parser for delimited tabular exports (CSV, TSV, TXT)."""

    name: ClassVar[str] = "csv_tsv"
    supported_extensions: ClassVar[frozenset[str]] = frozenset({".csv", ".tsv", ".txt"})

    def __init__(
        self,
        delimiter: str | None = None,
        encoding: str = "utf-8-sig",
        date_formats: list[str] | None = None,
        decimal_separator: str = ".",
        thousands_separator: str = ",",
    ) -> None:
        """Initialize CSVParser configuration.

        Args:
            delimiter: Specific delimiter to enforce, or None to auto-sniff.
            encoding: Text encoding (default: 'utf-8-sig' to strip Excel BOMs).
            date_formats: Ordered fallback list of date format strings.
            decimal_separator: Decimal point character (default: '.').
            thousands_separator: Thousands grouping character (default: ',').
        """
        self.delimiter = delimiter
        self.encoding = encoding
        self.date_formats = date_formats or DEFAULT_DATE_FORMATS
        self.decimal_separator = decimal_separator
        self.thousands_separator = thousands_separator
        self.column_mapper = ColumnMapper()

    def parse(self, source: Path | IO[str] | IO[bytes]) -> ParseResult:
        """Parse raw text from a Path or text/byte stream into a ParseResult.

        Raises:
            UnicodeDecodeError: If file encoding cannot be decoded (intentional fail-loud).
            FileNotFoundError: If the source path does not exist on disk.
        """
        source_name: str
        if isinstance(source, Path):
            source_name = str(source)
            raw_text = source.read_text(encoding=self.encoding)
        else:
            source_name = getattr(source, "name", "<stream>")
            raw_content = source.read()
            if isinstance(raw_content, bytes):
                raw_text = raw_content.decode(self.encoding)
            else:
                raw_text = raw_content

        if not raw_text or not raw_text.strip():
            return ParseResult(transactions=[], errors=[], source=source_name)

        # Normalize CRLF line endings
        raw_text = raw_text.replace("\r\n", "\n").replace("\r", "\n")

        # Detect delimiter if not explicitly configured
        delimiter = self.delimiter
        if delimiter is None:
            sample = raw_text[:4096]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                delimiter = dialect.delimiter
            except (csv.Error, TypeError):
                delimiter = ","

        # Read rows using csv.reader
        reader = csv.reader(io.StringIO(raw_text), delimiter=delimiter)
        raw_rows: list[list[str]] = [
            [cell.strip() for cell in r] for r in reader if any(cell.strip() for cell in r)
        ]

        if not raw_rows:
            return ParseResult(transactions=[], errors=[], source=source_name)

        # Detect schema (headers and column mapping)
        schema = self.column_mapper.detect_schema(raw_rows)
        if not schema.is_usable:
            header_row_num = schema.header_row_index + 1 if schema.header_row_index >= 0 else 1
            err = self._make_error(
                row_number=header_row_num,
                message=f"Unusable schema: missing {schema.missing_required_fields}",
            )
            return ParseResult(transactions=[], errors=[err], source=source_name)

        transactions: list[Transaction] = []
        errors: list[ParseError] = []

        data_rows = raw_rows[schema.header_row_index + 1 :]
        for offset, row in enumerate(data_rows, start=1):
            row_number = schema.header_row_index + 1 + offset

            # Build canonical dictionary from mapped source headers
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
