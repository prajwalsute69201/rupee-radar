"""Statement parser layer.

Provides the base parser interface, result containers, header and column
detectors, and concrete adapters for converting raw external statements into
canonical Transaction models.
"""

from __future__ import annotations

from .base import BaseParser, BaseStatementParser, ParseError, ParseResult
from .csv_parser import CSVParser
from .detector import ColumnMapper, DetectedSchema, HeaderDetector
from .pdf_parser import PDFParser
from .xlsx_parser import XLSXParser

__all__ = [
    "BaseParser",
    "BaseStatementParser",
    "CSVParser",
    "ColumnMapper",
    "DetectedSchema",
    "HeaderDetector",
    "PDFParser",
    "ParseError",
    "ParseResult",
    "XLSXParser",
]
