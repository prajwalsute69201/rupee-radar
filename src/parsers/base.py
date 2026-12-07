"""Abstract base parser interface and standardized result containers.

This module defines the contract and common utilities for all financial
statement and transaction parsers (e.g., CSV, Excel, PDF).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import IO, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from src.models.transaction import Transaction


class ParseError(BaseModel):
    """Captures a row-level parsing or validation failure.

    Attributes:
        row_number: 1-based index of the row where the error occurred.
        message: Descriptive explanation of why the row failed parsing.
        raw_data: Optional dictionary containing the raw row data for auditing.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_number: int = Field(
        ge=0, description="1-based index of the failed row, or 0 for file-level errors"
    )
    message: str = Field(min_length=1, description="Descriptive error explanation")
    raw_data: dict[str, str] | None = Field(
        default=None, description="Original unparsed row data for auditing"
    )


class ParseResult(BaseModel):
    """Aggregated outcome of parsing a financial statement or export file.

    Attributes:
        transactions: List of successfully parsed and normalized Transaction objects.
        errors: List of ParseError objects encountered during parsing.
        source: Filename, path, or stream identifier for auditability.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    transactions: list[Transaction] = Field(
        default_factory=list, description="Successfully parsed transactions"
    )
    errors: list[ParseError] = Field(
        default_factory=list, description="Encountered row-level parse errors"
    )
    source: str = Field(description="Filename, URI, or identifier of the parsed source")

    @property
    def success_count(self) -> int:
        """Return the number of successfully parsed transactions."""
        return len(self.transactions)

    @property
    def error_count(self) -> int:
        """Return the count of parsing failures encountered."""
        return len(self.errors)

    @property
    def is_fully_successful(self) -> bool:
        """Return True if parsing completed with zero errors."""
        return len(self.errors) == 0

    @property
    def is_partial(self) -> bool:
        """Return True if some transactions were parsed, but errors were also logged."""
        return len(self.transactions) > 0 and len(self.errors) > 0


class BaseParser(ABC):
    """Abstract base class defining the contract for statement and transaction parsers.

    Contract:
    - Empty file: Parsers must return a ParseResult with zero transactions and
      zero errors.
    - Missing header row: Parsers must return a single ParseError at row 1, with
      zero transactions.
    - Extra unknown columns: Parsers must ignore extraneous columns by default;
      record a ParseError only if a mandatory column is missing or unparseable.
    - Encoding issues: Parsers must raise UnicodeDecodeError rather than
      silently swallowing or substituting corrupt bytes (fail loudly on unreadable files).
    """

    name: ClassVar[str]
    supported_extensions: ClassVar[frozenset[str]]

    @abstractmethod
    def parse(self, source: Path | IO[str] | IO[bytes]) -> ParseResult:
        """Parse raw external data from a file path or in-memory text stream.

        Responsible for:
        1. Reading and decoding the source stream.
        2. Detecting headers and iterating through data rows.
        3. Invoking `_map_row` for each tabular row.
        4. Aggregating valid Transaction instances and ParseError instances into ParseResult.

        Args:
            source: Local filesystem Path or file-like IO[str] object (e.g. io.StringIO).

        Returns:
            ParseResult containing successfully parsed transactions and row errors.

        Raises:
            UnicodeDecodeError: If file encoding cannot be decoded.
            FileNotFoundError: If the source path does not exist on disk.
        """
        ...

    @abstractmethod
    def _map_row(self, row: dict[str, str], row_number: int) -> Transaction | ParseError:
        """Map a single raw row dictionary to a canonical Transaction or ParseError.

        This method encapsulates row-level conversion and normalization logic,
        isolating it from file I/O and iteration.

        Args:
            row: Key-value string pairs representing columns of a single row.
            row_number: 1-based index of the row within the statement source.

        Returns:
            A valid Transaction on success, or a ParseError explaining why conversion failed.
        """
        ...

    def can_handle(self, source: Path) -> bool:
        """Determine if this parser can process the given file based on its extension.

        Args:
            source: Filesystem path to evaluate.

        Returns:
            True if the file extension (case-insensitive) is in supported_extensions.
        """
        return source.suffix.lower() in self.supported_extensions

    def _make_error(
        self,
        row_number: int,
        message: str,
        raw_data: dict[str, str] | None = None,
    ) -> ParseError:
        """Helper to construct a standardized ParseError instance.

        Args:
            row_number: 1-based index of the failed row.
            message: Descriptive error message explaining the failure.
            raw_data: Optional dictionary containing raw row contents.

        Returns:
            A new ParseError instance.
        """
        return ParseError(row_number=row_number, message=message, raw_data=raw_data)

    def _validate_row_dict(self, row: dict[str, str], required_keys: set[str]) -> list[str]:
        """Validate that all mandatory column keys exist in the row dictionary.

        Args:
            row: Row dictionary being inspected.
            required_keys: Set of required column headers.

        Returns:
            Sorted list of missing column key names (empty list if all required keys exist).
        """
        missing = required_keys - row.keys()
        return sorted(missing)

    def __repr__(self) -> str:
        """Return human-readable diagnostic representation."""
        exts = (
            ", ".join(sorted(self.supported_extensions))
            if hasattr(self, "supported_extensions")
            else ""
        )
        parser_name = getattr(self, "name", self.__class__.__name__)
        return f"<{self.__class__.__name__}(name='{parser_name}', extensions=[{exts}])>"


# Canonical alias for backward and forward compatibility
BaseStatementParser = BaseParser
