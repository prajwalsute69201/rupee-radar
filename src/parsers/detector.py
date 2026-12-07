"""Header row and column auto-detection layer for tabular bank exports.

This module inspects raw row grids (CSV, TSV, spreadsheets) to:
1. Identify the 0-based header row index using a composite text/uniqueness heuristic.
2. Map source column headers to canonical Transaction model fields via exact and
   fuzzy alias resolution.

Typical concrete parser integration:
    detector = ColumnMapper()
    schema = detector.detect_schema(raw_rows)
    if not schema.is_usable:
        raise ValueError(f"Cannot parse file: missing required fields {schema.missing_required_fields}")
    data_rows = raw_rows[schema.header_row_index + 1:]
"""

from __future__ import annotations

import re
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field
from rapidfuzz import fuzz, process

# Canonical field aliases recognized across international and Indian bank exports
CANONICAL_ALIASES: dict[str, list[str]] = {
    "date": [
        "date",
        "transaction date",
        "posting date",
        "posted date",
        "value date",
        "trans date",
        "txn date",
        "booking date",
    ],
    "amount": [
        "amount",
        "transaction amount",
        "debit",
        "credit",
        "value",
        "sum",
        "amt",
        "withdrawal",
        "deposit",
        "total amount",
    ],
    "description": [
        "description",
        "memo",
        "details",
        "narrative",
        "payee",
        "merchant",
        "transaction details",
        "narration",
        "particulars",
        "remarks",
        "transaction description",
    ],
    "category": [
        "category",
        "type",
        "transaction type",
        "class",
    ],
    "merchant": [
        "merchant",
        "payee",
        "vendor",
        "counterparty",
    ],
    "account": [
        "account",
        "account name",
        "account number",
        "card",
        "account no",
    ],
}

REQUIRED_FIELDS: frozenset[str] = frozenset({"date", "amount", "description"})


class DetectedSchema(BaseModel):
    """Schema metadata resulting from header and column detection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    header_row_index: int = Field(
        description="0-based index of the detected header row, or -1 if headerless"
    )
    headers: list[str] = Field(
        default_factory=list, description="Raw header strings detected in the file"
    )
    column_mapping: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping from source column name to canonical transaction field name",
    )
    unmapped_columns: list[str] = Field(
        default_factory=list,
        description="Source columns that could not be mapped to any canonical field",
    )
    missing_required_fields: list[str] = Field(
        default_factory=list,
        description="Mandatory canonical fields not detected in the source columns",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Mapping confidence score based on required fields found (0.0 to 1.0)",
    )

    @property
    def is_usable(self) -> bool:
        """Return True if a header was detected and all required fields are mapped."""
        return self.header_row_index >= 0 and len(self.missing_required_fields) == 0


class HeaderDetector:
    """Detects the 0-based header row index in raw tabular data using a composite heuristic."""

    NUMERIC_PATTERN: ClassVar[re.Pattern[str]] = re.compile(
        r"^[+-]?\s*[\$₹€£]?\s*\(?\d[\d,]*(\.\d+)?\)?\s*(dr|cr)?$",
        re.IGNORECASE,
    )
    DATE_PATTERN: ClassVar[re.Pattern[str]] = re.compile(
        r"^(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[-\s][A-Za-z]{3}[-\s]\d{2,4})(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?$"
    )

    def __init__(self, max_scan_rows: int = 20, min_columns: int = 2) -> None:
        """Initialize detector parameters.

        Args:
            max_scan_rows: Maximum leading rows to inspect (default: 20).
            min_columns: Minimum non-empty cells required for a valid header row (default: 2).
        """
        self.max_scan_rows = max_scan_rows
        self.min_columns = min_columns

    @classmethod
    def _is_numeric_or_date(cls, cell: str) -> bool:
        """Check whether a cell value appears to be a number, currency, or date."""
        cleaned = cell.strip()
        if not cleaned:
            return False

        if cls.NUMERIC_PATTERN.match(cleaned):
            return True

        if cls.DATE_PATTERN.match(cleaned):
            return True

        return False

    def detect(self, rows: list[list[str]]) -> int:
        """Scan leading rows and identify the most probable header row index.

        Scores rows using:
            score = non_empty_count * text_ratio * uniqueness_ratio

        Returns:
            0-based index of the detected header row, or -1 if no row qualifies.
        """
        best_index = -1
        best_score = -1.0

        limit = min(len(rows), self.max_scan_rows)
        for idx in range(limit):
            row = rows[idx]
            non_empty_cells = [c.strip() for c in row if c and c.strip()]
            count = len(non_empty_cells)

            # Skip rows with fewer than min_columns
            if count < self.min_columns:
                continue

            text_cells = [c for c in non_empty_cells if not self._is_numeric_or_date(c)]
            text_ratio = len(text_cells) / count
            unique_ratio = len({c.lower() for c in non_empty_cells}) / count

            # Threshold validation: headers must be predominantly textual and unique
            if text_ratio < 0.5 or unique_ratio < 0.5:
                continue

            score = count * text_ratio * unique_ratio
            if score > best_score:
                best_score = score
                best_index = idx

        return best_index


class ColumnMapper:
    """Maps raw source headers to canonical transaction fields using exact and fuzzy matching."""

    def __init__(
        self,
        detector: HeaderDetector | None = None,
        fuzzy_threshold: float = 80.0,
    ) -> None:
        """Initialize mapper with a header detector and fuzzy matching threshold."""
        self.detector = detector or HeaderDetector()
        self.fuzzy_threshold = fuzzy_threshold

    @staticmethod
    def _normalize(text: str) -> str:
        """Lowercase, strip, and collapse contiguous whitespace."""
        return re.sub(r"\s+", " ", text.strip().lower())

    def map(self, headers: list[str]) -> dict[str, str]:
        """Map raw header names to canonical field names.

        Handles duplicate header collisions: if two source headers map to the same
        canonical field, the first match is retained and subsequent headers remain unmapped.

        Args:
            headers: List of raw header strings from the source file.

        Returns:
            Dictionary mapping original header strings to canonical field names.
        """
        mapping: dict[str, str] = {}
        assigned_canonical: set[str] = set()

        # Pass 1: Exact matches (case-insensitive, normalized)
        for h in headers:
            norm = self._normalize(h)
            for canonical_field, aliases in CANONICAL_ALIASES.items():
                if norm in aliases:
                    if canonical_field not in assigned_canonical:
                        mapping[h] = canonical_field
                        assigned_canonical.add(canonical_field)
                    break

        # Pass 2: Fuzzy matching for remaining unmapped headers
        unmapped_headers = [h for h in headers if h not in mapping]
        if unmapped_headers:
            # Build list of candidate aliases for canonical fields that are not yet assigned
            candidate_aliases: list[tuple[str, str]] = [
                (alias, canonical_field)
                for canonical_field, aliases in CANONICAL_ALIASES.items()
                if canonical_field not in assigned_canonical
                for alias in aliases
            ]

            if candidate_aliases:
                alias_strings = [c[0] for c in candidate_aliases]
                for h in unmapped_headers:
                    norm = self._normalize(h)
                    result = process.extractOne(
                        norm,
                        alias_strings,
                        scorer=fuzz.WRatio,
                        score_cutoff=self.fuzzy_threshold,
                    )
                    if result is not None:
                        matched_alias, _score, _index = result
                        # Find the corresponding canonical field
                        matched_field = next(
                            c[1] for c in candidate_aliases if c[0] == matched_alias
                        )
                        if matched_field not in assigned_canonical:
                            mapping[h] = matched_field
                            assigned_canonical.add(matched_field)
                            # Remove this field from future candidates to prevent collision
                            candidate_aliases = [
                                c for c in candidate_aliases if c[1] != matched_field
                            ]
                            alias_strings = [c[0] for c in candidate_aliases]

        return mapping

    def detect_schema(self, rows: list[list[str]]) -> DetectedSchema:
        """Detect the header row and produce a complete DetectedSchema model.

        Args:
            rows: Raw tabular rows (already decoded strings).

        Returns:
            DetectedSchema containing mapping, unmapped headers, and confidence.
        """
        header_index = self.detector.detect(rows)
        if header_index == -1:
            return DetectedSchema(
                header_row_index=-1,
                headers=[],
                column_mapping={},
                unmapped_columns=[],
                missing_required_fields=sorted(REQUIRED_FIELDS),
                confidence=0.0,
            )

        raw_headers = rows[header_index]
        column_mapping = self.map(raw_headers)
        unmapped_columns = [h for h in raw_headers if h not in column_mapping]
        mapped_canonical = set(column_mapping.values())
        missing_required = sorted(REQUIRED_FIELDS - mapped_canonical)

        matched_count = len(REQUIRED_FIELDS) - len(missing_required)
        confidence = round(matched_count / len(REQUIRED_FIELDS), 2)

        return DetectedSchema(
            header_row_index=header_index,
            headers=raw_headers,
            column_mapping=column_mapping,
            unmapped_columns=unmapped_columns,
            missing_required_fields=missing_required,
            confidence=confidence,
        )
