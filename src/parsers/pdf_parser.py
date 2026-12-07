"""Concrete PDF financial statement parser with positional table reconstruction.

Extracts positioned text fragments using pdfplumber, reconstructs rows and columns
via vertical and horizontal clustering heuristics, and maps columns to canonical
Transaction fields without relying on visual ruling lines.

Critical Design Principles:
- No OCR: Scanned or image-only PDFs without a text layer fail loudly.
- Positional Clustering: Groups text tokens by vertical 'top' coordinates and
  horizontal column anchors to handle borderless tables.
- Multi-line Descriptions: Appends continuation rows lacking dates/amounts to the
  preceding transaction description.
- Debit / Credit Split: Normalizes separate Debit and Credit columns into a
  single signed Decimal amount.
"""

from __future__ import annotations

import hashlib
import io
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, Any, ClassVar

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfminer.pdfparser import PDFSyntaxError
from pydantic import ValidationError

from src.models.transaction import Transaction, TransactionCategory
from src.parsers.base import BaseParser, ParseError, ParseResult
from src.parsers.csv_parser import DEFAULT_DATE_FORMATS, _parse_amount, _parse_date

DEFAULT_HEADER_KEYWORDS: list[str] = [
    "date",
    "description",
    "amount",
    "balance",
    "debit",
    "credit",
    "memo",
    "narrative",
    "particulars",
    "withdrawals",
    "deposits",
]


def _parse_page_ranges(pages_str: str, max_pages: int) -> list[int]:
    """Parse a 1-based page range string (e.g., '1-3,5') into sorted 0-based indices."""
    indices: set[int] = set()
    for part in pages_str.split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        if "-" in cleaned:
            start_str, end_str = cleaned.split("-", 1)
            start = max(1, int(start_str.strip()))
            end = min(max_pages, int(end_str.strip()))
            for p in range(start, end + 1):
                indices.add(p - 1)
        else:
            p = int(cleaned)
            if 1 <= p <= max_pages:
                indices.add(p - 1)
    return sorted(indices)


def _map_header_text_to_canonical(text: str) -> str | None:
    """Resolve raw header text tokens to canonical field identifiers."""
    norm = re.sub(r"\s+", " ", text.strip().lower())
    tokens = set(norm.split())

    # Date
    if any(t in tokens for t in ["date", "dt"]) or any(
        k in norm for k in ["transaction date", "posting date", "value date"]
    ):
        return "date"

    # Description (matched before short tokens to avoid sub-word collisions)
    if any(
        t in tokens
        for t in ["description", "narration", "particulars", "details", "memo", "remarks"]
    ):
        return "description"

    # Debit
    if (
        any(t in tokens for t in ["debit", "withdrawal", "withdrawals", "dr"])
        or "debit" in norm
        or "dr." in tokens
    ):
        return "debit"

    # Credit
    if (
        any(t in tokens for t in ["credit", "deposit", "deposits", "cr"])
        or "credit" in norm
        or "cr." in tokens
    ):
        return "credit"

    # Balance
    if any(t in tokens for t in ["balance", "bal"]) or "balance" in norm:
        return "balance"

    # Amount
    if any(t in tokens for t in ["amount", "amt", "value", "sum"]) or "amount" in norm:
        return "amount"

    # Category
    if any(t in tokens for t in ["category", "type"]) or "category" in norm:
        return "category"

    # Account
    if any(t in tokens for t in ["account", "card"]) or "account" in norm:
        return "account"

    # Merchant
    if any(t in tokens for t in ["merchant", "payee", "vendor"]):
        return "merchant"

    return None


class PDFParser(BaseParser):
    """Concrete parser for bank statements exported as text-layer PDFs."""

    name: ClassVar[str] = "pdf"
    supported_extensions: ClassVar[frozenset[str]] = frozenset({".pdf"})

    def __init__(
        self,
        pages: str | None = None,
        row_y_tolerance: float = 3.0,
        column_snap_tolerance: float = 5.0,
        min_table_words: int = 4,
        header_keywords: list[str] | None = None,
        date_formats: list[str] | None = None,
        decimal_separator: str = ".",
        thousands_separator: str = ",",
    ) -> None:
        """Initialize PDFParser configuration.

        Args:
            pages: Page range specification (e.g. '1-3,5') or None for all pages.
            row_y_tolerance: Vertical distance (points) to cluster words on the same line.
            column_snap_tolerance: Horizontal distance (points) to merge multi-word headers.
            min_table_words: Minimum words required to qualify a line as a table row.
            header_keywords: Keywords to look for when identifying the table header row.
            date_formats: Fallback list of date formats for strptime.
            decimal_separator: Decimal separator (default: '.').
            thousands_separator: Thousands grouping separator (default: ',').
        """
        self.pages = pages
        self.row_y_tolerance = row_y_tolerance
        self.column_snap_tolerance = column_snap_tolerance
        self.min_table_words = min_table_words
        self.header_keywords = header_keywords or DEFAULT_HEADER_KEYWORDS
        self.date_formats = date_formats or DEFAULT_DATE_FORMATS
        self.decimal_separator = decimal_separator
        self.thousands_separator = thousands_separator

    def parse(self, source: Path | IO[str] | IO[bytes]) -> ParseResult:
        """Parse a bank statement PDF and extract canonical transactions.

        Raises:
            FileNotFoundError: If the source path does not exist.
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

        # 1. Open PDF with security and syntax error handling
        try:
            pdf = pdfplumber.open(file_or_stream)
        except PDFPasswordIncorrect:
            return ParseResult(
                transactions=[],
                errors=[
                    self._make_error(
                        row_number=0,
                        message="Cannot open PDF: document is encrypted or password-protected.",
                    )
                ],
                source=source_name,
            )
        except (PDFSyntaxError, FileNotFoundError, Exception) as open_err:
            return ParseResult(
                transactions=[],
                errors=[self._make_error(row_number=0, message=f"Cannot open PDF: {open_err}")],
                source=source_name,
            )

        try:
            total_pages = len(pdf.pages)
            if total_pages == 0:
                return ParseResult(transactions=[], errors=[], source=source_name)

            page_indices = (
                _parse_page_ranges(self.pages, total_pages)
                if self.pages
                else list(range(total_pages))
            )

            all_transactions: list[Transaction] = []
            all_errors: list[ParseError] = []
            total_words_found = 0

            # 2. Iterate pages
            for page_idx in page_indices:
                page = pdf.pages[page_idx]
                words = page.extract_words(
                    use_text_flow=False,
                    keep_blank_chars=False,
                    x_tolerance=3,
                    y_tolerance=3,
                )
                total_words_found += len(words)

                if not words:
                    continue

                page_result = self._parse_page_words(
                    words, page.width, page_num=page_idx + 1, existing_txns=all_transactions
                )
                all_transactions.extend(page_result.transactions)
                all_errors.extend(page_result.errors)

            # 3. Detect scanned / non-text PDFs
            if total_words_found == 0:
                return ParseResult(
                    transactions=[],
                    errors=[
                        self._make_error(
                            row_number=0,
                            message="No text layer detected — scanned PDFs are not supported without OCR",
                        )
                    ],
                    source=source_name,
                )

            return ParseResult(transactions=all_transactions, errors=all_errors, source=source_name)
        finally:
            pdf.close()

    def _parse_page_words(
        self,
        words: list[dict[str, Any]],
        page_width: float,
        page_num: int,
        existing_txns: list[Transaction],
    ) -> ParseResult:
        """Process words on a single page into transactions and errors."""
        # 1. Cluster words into visual rows by vertical top proximity
        sorted_words = sorted(words, key=lambda w: (w["top"], w["x0"]))
        grouped_rows: list[list[dict[str, Any]]] = []

        for w in sorted_words:
            placed = False
            for row in grouped_rows:
                avg_top = sum(item["top"] for item in row) / len(row)
                if abs(w["top"] - avg_top) <= self.row_y_tolerance:
                    row.append(w)
                    placed = True
                    break
            if not placed:
                grouped_rows.append([w])

        # Sort each row horizontally by x0
        for row in grouped_rows:
            row.sort(key=lambda w: w["x0"])

        if not grouped_rows:
            return ParseResult(transactions=[], errors=[], source=f"page_{page_num}")

        # 2. Detect header row by matching keywords
        header_row_idx = -1
        for idx, row in enumerate(grouped_rows[:30]):
            row_texts = [w["text"].lower() for w in row]
            matches = [
                kw for kw in self.header_keywords if any(kw in word_text for word_text in row_texts)
            ]
            if len(matches) >= 2:
                header_row_idx = idx
                break

        if header_row_idx == -1:
            err = self._make_error(
                row_number=1,
                message=f"No recognizable header row found on page {page_num} (looked for: {self.header_keywords})",
            )
            return ParseResult(transactions=[], errors=[err], source=f"page_{page_num}")

        # 3. Build column boundaries from header row anchors
        header_words = grouped_rows[header_row_idx]
        anchors = self._merge_header_words(header_words)
        if not anchors:
            err = self._make_error(
                row_number=1,
                message=f"Failed to extract header anchors on page {page_num}",
            )
            return ParseResult(transactions=[], errors=[err], source=f"page_{page_num}")

        columns = self._build_columns(anchors, page_width)

        # Validate schema usability
        mapped_keys = {col["canonical"] for col in columns if col["canonical"]}
        has_amount = "amount" in mapped_keys or ("debit" in mapped_keys or "credit" in mapped_keys)
        if "date" not in mapped_keys or "description" not in mapped_keys or not has_amount:
            missing_fields = []
            if "date" not in mapped_keys:
                missing_fields.append("date")
            if "description" not in mapped_keys:
                missing_fields.append("description")
            if not has_amount:
                missing_fields.append("amount (or debit/credit)")
            err = self._make_error(
                row_number=header_row_idx + 1,
                message=f"Unusable schema on page {page_num}: missing {missing_fields}",
            )
            return ParseResult(transactions=[], errors=[err], source=f"page_{page_num}")

        # 4. Reconstruct data rows
        transactions: list[Transaction] = []
        errors: list[ParseError] = []

        data_rows = grouped_rows[header_row_idx + 1 :]
        for offset, row_words in enumerate(data_rows, start=1):
            row_number = header_row_idx + 1 + offset

            # Filter rows with fewer words than min_table_words unless it's a description continuation
            row_dict = self._assign_words_to_columns(row_words, columns)

            # Check for multi-line description continuation
            has_date = bool(row_dict.get("date", "").strip())
            has_amt = bool(
                row_dict.get("amount", "").strip()
                or row_dict.get("debit", "").strip()
                or row_dict.get("credit", "").strip()
            )
            desc_part = row_dict.get("description", "").strip()

            if not has_date and not has_amt:
                if desc_part and (transactions or existing_txns):
                    target = transactions[-1] if transactions else existing_txns[-1]
                    updated = target.model_copy(
                        update={"description": f"{target.description} {desc_part}"}
                    )
                    if transactions:
                        transactions[-1] = updated
                    else:
                        existing_txns[-1] = updated
                continue

            # Skip rows where no mapped fields contain content
            if not any(v.strip() for v in row_dict.values()):
                continue

            result = self._map_row(row_dict, row_number)
            if isinstance(result, Transaction):
                transactions.append(result)
            else:
                errors.append(result)

        return ParseResult(transactions=transactions, errors=errors, source=f"page_{page_num}")

    def _merge_header_words(self, words: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Merge horizontally contiguous header words that belong to the same column."""
        if not words:
            return []

        merged: list[dict[str, Any]] = []
        current = {
            "text": words[0]["text"],
            "x0": words[0]["x0"],
            "x1": words[0]["x1"],
        }

        for w in words[1:]:
            gap = w["x0"] - current["x1"]
            if gap <= (self.column_snap_tolerance * 2):
                current["text"] += f" {w['text']}"
                current["x1"] = w["x1"]
            else:
                merged.append(current)
                current = {"text": w["text"], "x0": w["x0"], "x1": w["x1"]}

        merged.append(current)
        return merged

    @staticmethod
    def _build_columns(anchors: list[dict[str, Any]], page_width: float) -> list[dict[str, Any]]:
        """Calculate column bounding intervals from sorted header anchors."""
        columns: list[dict[str, Any]] = []
        num_anchors = len(anchors)

        for i, anchor in enumerate(anchors):
            # Left boundary
            if i == 0:
                left = 0.0
            else:
                left = (anchors[i - 1]["x1"] + anchor["x0"]) / 2.0

            # Right boundary
            if i == num_anchors - 1:
                right = page_width
            else:
                right = (anchor["x1"] + anchors[i + 1]["x0"]) / 2.0

            canonical = _map_header_text_to_canonical(anchor["text"])
            columns.append(
                {
                    "name": anchor["text"],
                    "canonical": canonical,
                    "x0": left,
                    "x1": right,
                }
            )

        return columns

    @staticmethod
    def _assign_words_to_columns(
        words: list[dict[str, Any]], columns: list[dict[str, Any]]
    ) -> dict[str, str]:
        """Assign words in a line to columns based on horizontal midpoint interval."""
        row_dict: dict[str, str] = {}
        column_word_map: dict[str, list[str]] = {
            col["canonical"]: [] for col in columns if col["canonical"]
        }

        for w in words:
            # Check center coordinate for optimal snapped placement
            w_center = (w["x0"] + w["x1"]) / 2.0
            for col in columns:
                if col["canonical"] and col["x0"] <= w_center < col["x1"]:
                    column_word_map[col["canonical"]].append(w["text"])
                    break

        for canonical_key, parts in column_word_map.items():
            row_dict[canonical_key] = " ".join(parts).strip()

        return row_dict

    def _map_row(self, row: dict[str, str], row_number: int) -> Transaction | ParseError:
        """Map canonical dictionary columns of a single PDF row to a Transaction."""
        # 1. Required fields check
        if not row.get("date", "").strip():
            return self._make_error(
                row_number=row_number,
                message="Missing required field: date",
                raw_data=row,
            )
        if not row.get("description", "").strip():
            return self._make_error(
                row_number=row_number,
                message="Missing required field: description",
                raw_data=row,
            )

        # 2. Amount resolution: check 'amount' or separate 'debit' / 'credit'
        raw_amount = row.get("amount", "").strip()
        raw_debit = row.get("debit", "").strip()
        raw_credit = row.get("credit", "").strip()
        if raw_debit in ("-", "--", "—", "N/A", "NA"):
            raw_debit = ""
        if raw_credit in ("-", "--", "—", "N/A", "NA"):
            raw_credit = ""

        parsed_amount: Decimal
        if raw_amount:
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
        elif raw_debit or raw_credit:
            try:
                if raw_debit and raw_credit:
                    d_val = _parse_amount(
                        raw_debit, self.decimal_separator, self.thousands_separator
                    )
                    c_val = _parse_amount(
                        raw_credit, self.decimal_separator, self.thousands_separator
                    )
                    parsed_amount = c_val - abs(d_val)
                elif raw_debit:
                    d_val = _parse_amount(
                        raw_debit, self.decimal_separator, self.thousands_separator
                    )
                    parsed_amount = -abs(d_val)
                else:
                    c_val = _parse_amount(
                        raw_credit, self.decimal_separator, self.thousands_separator
                    )
                    parsed_amount = abs(c_val)
            except (ValueError, InvalidOperation) as err:
                return self._make_error(
                    row_number=row_number,
                    message=f"Unparseable debit/credit amount: {err}",
                    raw_data=row,
                )
        else:
            return self._make_error(
                row_number=row_number,
                message="Missing required field: amount (neither amount, debit, nor credit provided)",
                raw_data=row,
            )

        # 3. Parse date
        raw_date = row["date"].strip()
        try:
            parsed_date = _parse_date(raw_date, self.date_formats)
        except ValueError:
            return self._make_error(
                row_number=row_number,
                message=f"Unparseable date: {raw_date!r}",
                raw_data=row,
            )

        # 4. Description
        desc = row["description"].strip()

        # 5. Category (best-effort)
        raw_category = row.get("category", "").strip()
        category: TransactionCategory
        if raw_category:
            try:
                category = TransactionCategory(raw_category.upper())
            except ValueError:
                category = TransactionCategory.OTHER
        else:
            category = TransactionCategory.OTHER

        # 6. Optional metadata & Balance
        merchant = row.get("merchant", "").strip() or None
        account = row.get("account", "").strip() or None
        notes_parts: list[str] = []
        if row.get("balance", "").strip():
            notes_parts.append(f"balance: {row['balance'].strip()}")
        if row.get("notes", "").strip():
            notes_parts.append(row["notes"].strip())
        notes = " | ".join(notes_parts) if notes_parts else None

        # 7. Generate deterministic ID hash
        raw_hash_seed = f"{parsed_date}|{parsed_amount}|{desc}|{row_number}".encode()
        txn_id = hashlib.sha256(raw_hash_seed).hexdigest()[:16]

        # 8. Instantiate Transaction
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
