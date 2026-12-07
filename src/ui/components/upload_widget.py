"""Stateless file upload and pre-parse validation component for Streamlit.

Renders the statement uploader and validates file extension, size limits,
text encoding (CSV/TSV), and magic bytes (XLSX/PDF) before handing the reset
file handle off to the downstream parser pipeline (Tasks 1.3-1.5).

Integration Contract
--------------------
The widget is intentionally stateless and pure: it validates the upload and
returns an :class:`UploadResult`, leaving session persistence and parsing to
the caller (``src/ui/app.py`` / Task 8.3)::

    upload_widget = UploadWidget(max_size_mb=50)
    result = upload_widget.render("Upload your bank statement")

    if result is not None and result.is_valid:
        st.session_state["upload_result"] = result  # caller owns session state

Downstream parsers receive ``result.uploaded_file`` with the stream pointer
guaranteed to be reset at byte ``0``, though parsers should still call
``.seek(0)`` defensively.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

import streamlit as st
from pydantic import BaseModel, ConfigDict

_DEFAULT_ALLOWED_EXTENSIONS: tuple[str, ...] = ("csv", "tsv", "xlsx", "pdf")
_CSV_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
_PEEK_BYTES = 8192
_PREVIEW_LINE_LIMIT = 100
_XLSX_MAGIC_HEADERS: tuple[bytes, ...] = (b"PK\x03\x04", b"PK\x05\x06")
_PDF_MAGIC_HEADER = b"%PDF-"
_ALLOWED_CONTROL_BYTES = frozenset({9, 10, 11, 12, 13})  # \t, \n, \v, \f, \r


class UploadStatus(StrEnum):
    """Pre-parse validation outcomes for uploaded statement files."""

    VALID = "valid"
    EMPTY = "empty"
    WRONG_TYPE = "wrong_type"
    TOO_LARGE = "too_large"
    ENCODING_ERROR = "encoding_error"
    STRUCTURE_ERROR = "structure_error"


class UploadResult(BaseModel):
    """Immutable pre-parse validation summary returned by :class:`UploadWidget`.

    Stores only lightweight metadata and the Streamlit file handle (set to
    ``None`` whenever validation fails). Raw file contents are never stored.
    """

    model_config = ConfigDict(frozen=True)

    status: UploadStatus
    uploaded_file: Any | None = None
    file_name: str | None = None
    file_size_bytes: int | None = None
    detected_format: str | None = None
    encoding: str | None = None
    row_count_preview: int | None = None
    error_message: str | None = None

    @property
    def is_valid(self) -> bool:
        """Return ``True`` when validation passed and a file handle is present."""
        return self.status == UploadStatus.VALID and self.uploaded_file is not None


def _looks_like_binary(head: bytes) -> bool:
    """Detect NUL bytes, non-text control bytes, or ZIP/PDF headers in CSV/TSV bytes."""
    if head.startswith(_XLSX_MAGIC_HEADERS) or head.startswith(_PDF_MAGIC_HEADER):
        return True
    if b"\x00" in head:
        return True
    return any(byte < 0x20 and byte not in _ALLOWED_CONTROL_BYTES for byte in head)


def _decode_csv_head(head: bytes, *, is_truncated: bool) -> tuple[str, str] | None:
    """Attempt decoding CSV/TSV header bytes across supported Indian bank exports.

    Tries ``utf-8-sig``, ``utf-8``, ``cp1252``, and ``latin-1`` in order.
    Rejects binary payloads and C1 control-character sequences so renamed binary
    files (such as an XLSX renamed to ``.csv``) fail with ``ENCODING_ERROR``
    rather than slipping through ``latin-1``.
    """
    if _looks_like_binary(head):
        return None

    for enc in _CSV_ENCODINGS:
        sample = head
        try:
            decoded = sample.decode(enc)
        except UnicodeDecodeError as exc:
            # Handle a multi-byte UTF-8 sequence split at the 8 KB peek boundary.
            if (
                is_truncated
                and enc in ("utf-8-sig", "utf-8")
                and exc.reason == "unexpected end of data"
                and exc.start > 0
            ):
                try:
                    decoded = sample[: exc.start].decode(enc)
                except UnicodeDecodeError:
                    continue
            else:
                continue

        # ISO-8859-1 C1 controls (0x80-0x9F) indicate binary data rather than text.
        if enc == "latin-1" and any("\x80" <= ch <= "\x9f" for ch in decoded):
            continue
        return decoded, enc

    return None


class UploadWidget:
    """Stateless upload & pre-parse validation widget for bank statements.

    Enforces a per-widget ``max_upload_size`` limit alongside server-level
    ``server.maxUploadSize`` settings in ``.streamlit/config.toml``. Note that
    ``st.file_uploader(type=...)`` is a browser-side UX filter only; security
    and correctness rely on content sniffing inside :meth:`_validate`.
    """

    def __init__(
        self,
        *,
        max_size_mb: int = 50,
        allowed_extensions: list[str] | None = None,
    ) -> None:
        """Configure upload constraints.

        Args:
            max_size_mb: Maximum allowed file size in megabytes (per-widget
                override passed to ``st.file_uploader(max_upload_size=...)``).
            allowed_extensions: Permitted file extensions without leading dots.
                Defaults to ``["csv", "tsv", "xlsx", "pdf"]``.

        Raises:
            ValueError: If ``max_size_mb`` is not positive or no extensions remain.
        """
        if max_size_mb <= 0:
            raise ValueError("max_size_mb must be positive")

        raw_exts = (
            list(_DEFAULT_ALLOWED_EXTENSIONS) if allowed_extensions is None else allowed_extensions
        )
        normalized = [ext.lstrip(".").lower() for ext in raw_exts if ext.strip()]
        if not normalized:
            raise ValueError("allowed_extensions must contain at least one extension")

        self._max_size_mb = max_size_mb
        self._allowed_extensions = normalized

    @property
    def max_size_mb(self) -> int:
        """Return the maximum permitted upload size in megabytes."""
        return self._max_size_mb

    @property
    def allowed_extensions(self) -> list[str]:
        """Return a copy of the allowed lowercase file extensions."""
        return list(self._allowed_extensions)

    def render(self, label: str = "Upload your bank statement") -> UploadResult | None:
        """Render ``st.file_uploader``, validate any uploaded file, and show feedback.

        Single-file only (``accept_multiple_files=False``); multi-file batch
        uploads are out of scope.

        Args:
            label: Prompt displayed above the file uploader control.

        Returns:
            ``None`` if no file has been uploaded yet, or an :class:`UploadResult`
            describing validation outcome and metadata.
        """
        uploaded_file = st.file_uploader(
            label,
            type=self._allowed_extensions,
            accept_multiple_files=False,
            max_upload_size=self._max_size_mb,
        )
        if uploaded_file is None:
            return None

        result = self._validate(uploaded_file)
        self._display_feedback(result)
        return result

    def _display_feedback(self, result: UploadResult) -> None:
        """Render user-facing Streamlit status banners without logging filenames/PII."""
        size_mb = (result.file_size_bytes or 0) / (1024 * 1024)
        if result.status == UploadStatus.VALID:
            st.success(f"Ready to parse: {result.file_name} ({size_mb:.1f} MB)")
        elif result.status == UploadStatus.EMPTY:
            st.warning("The uploaded file is empty.")
        elif result.status == UploadStatus.WRONG_TYPE:
            st.error(
                "This file does not appear to be a valid CSV, XLSX, or PDF. "
                "Please check the file and try again."
            )
        elif result.status == UploadStatus.TOO_LARGE:
            st.error(f"File is {size_mb:.1f} MB — maximum is {self._max_size_mb} MB.")
        elif result.status == UploadStatus.ENCODING_ERROR:
            st.error("Could not decode the file. Please re-export as UTF-8 CSV.")
        elif result.status == UploadStatus.STRUCTURE_ERROR:
            st.error(f"File structure error: {result.error_message}")

    def _validate(self, uploaded_file: Any) -> UploadResult:
        """Validate extension, size, and format-specific content, resetting seek(0)."""
        file_name: str = str(getattr(uploaded_file, "name", "") or "")
        size: int = int(getattr(uploaded_file, "size", 0) or 0)

        try:
            # Step 1: Fast extension filter (UX check; content validation follows).
            ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
            if ext not in self._allowed_extensions:
                ext_label = f".{ext}" if ext else "(none)"
                return UploadResult(
                    status=UploadStatus.WRONG_TYPE,
                    file_name=file_name,
                    file_size_bytes=size,
                    error_message=f"Unsupported extension: {ext_label}",
                )

            # Step 2: Size guard before reading any content into memory.
            if size <= 0:
                return UploadResult(
                    status=UploadStatus.EMPTY,
                    file_name=file_name,
                    file_size_bytes=0,
                    error_message="Uploaded file is empty (0 bytes).",
                )

            max_bytes = self._max_size_mb * 1024 * 1024
            if size > max_bytes:
                return UploadResult(
                    status=UploadStatus.TOO_LARGE,
                    file_name=file_name,
                    file_size_bytes=size,
                    error_message=f"File exceeds {self._max_size_mb} MB limit.",
                )

            # Step 3: Format-specific content sniffing.
            if ext in ("csv", "tsv"):
                return self._validate_delimited_text(uploaded_file, file_name, size, ext)
            if ext == "xlsx":
                return self._validate_xlsx(uploaded_file, file_name, size)
            if ext == "pdf":
                return self._validate_pdf(uploaded_file, file_name, size)

            return UploadResult(
                status=UploadStatus.WRONG_TYPE,
                file_name=file_name,
                file_size_bytes=size,
                error_message=f"Unsupported extension: .{ext}",
            )
        finally:
            uploaded_file.seek(0)

    def _validate_delimited_text(
        self,
        uploaded_file: Any,
        file_name: str,
        size: int,
        ext: str,
    ) -> UploadResult:
        """Sniff encoding and minimum line structure for CSV/TSV uploads."""
        peek_len = min(_PEEK_BYTES, size)
        head: bytes = uploaded_file.read(peek_len)
        if not head:
            return UploadResult(
                status=UploadStatus.EMPTY,
                file_name=file_name,
                file_size_bytes=size,
                error_message="Uploaded file contains no readable bytes.",
            )

        decoded_result = _decode_csv_head(head, is_truncated=size > peek_len)
        if decoded_result is None:
            return UploadResult(
                status=UploadStatus.ENCODING_ERROR,
                file_name=file_name,
                file_size_bytes=size,
                error_message="Unable to decode CSV/TSV with UTF-8, CP1252, or Latin-1.",
            )

        decoded_text, encoding = decoded_result
        if not decoded_text.strip():
            return UploadResult(
                status=UploadStatus.EMPTY,
                file_name=file_name,
                file_size_bytes=size,
                error_message="Uploaded file contains only whitespace.",
            )

        # Shallow line-count check only; Task 1.2's detector validates headers/columns.
        non_empty_lines = [line for line in decoded_text.splitlines() if line.strip()]
        if len(non_empty_lines) < 2:
            return UploadResult(
                status=UploadStatus.STRUCTURE_ERROR,
                file_name=file_name,
                file_size_bytes=size,
                encoding=encoding,
                row_count_preview=len(non_empty_lines),
                error_message="CSV/TSV must contain at least 2 non-empty lines.",
            )

        return UploadResult(
            status=UploadStatus.VALID,
            uploaded_file=uploaded_file,
            file_name=file_name,
            file_size_bytes=size,
            detected_format=ext,
            encoding=encoding,
            row_count_preview=len(non_empty_lines[:_PREVIEW_LINE_LIMIT]),
        )

    def _validate_xlsx(self, uploaded_file: Any, file_name: str, size: int) -> UploadResult:
        """Verify ZIP archive magic bytes for XLSX uploads."""
        head: bytes = uploaded_file.read(4)
        if head not in _XLSX_MAGIC_HEADERS:
            return UploadResult(
                status=UploadStatus.STRUCTURE_ERROR,
                file_name=file_name,
                file_size_bytes=size,
                error_message="File does not appear to be a valid XLSX (missing ZIP header)",
            )
        return UploadResult(
            status=UploadStatus.VALID,
            uploaded_file=uploaded_file,
            file_name=file_name,
            file_size_bytes=size,
            detected_format="xlsx",
        )

    def _validate_pdf(self, uploaded_file: Any, file_name: str, size: int) -> UploadResult:
        """Verify %PDF- header magic bytes for PDF uploads."""
        head: bytes = uploaded_file.read(5)
        if head != _PDF_MAGIC_HEADER:
            return UploadResult(
                status=UploadStatus.STRUCTURE_ERROR,
                file_name=file_name,
                file_size_bytes=size,
                error_message="File does not appear to be a valid PDF (missing %PDF- header)",
            )
        return UploadResult(
            status=UploadStatus.VALID,
            uploaded_file=uploaded_file,
            file_name=file_name,
            file_size_bytes=size,
            detected_format="pdf",
        )
