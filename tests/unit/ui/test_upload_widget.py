"""Unit tests for the Streamlit file upload and pre-parse validation widget."""

from __future__ import annotations

import io
from unittest.mock import patch

import pytest

from src.ui.components import UploadResult, UploadStatus, UploadWidget


class _FakeUploadedFile(io.BytesIO):
    """In-memory stand-in for Streamlit's UploadedFile."""

    def __init__(self, name: str, content: bytes, *, size_override: int | None = None) -> None:
        super().__init__(content)
        self.name = name
        self.size = len(content) if size_override is None else size_override


class TestUploadWidget:
    """Validation, magic-byte sniffing, encoding detection, and UI feedback tests."""

    def setup_method(self) -> None:
        self.widget = UploadWidget(max_size_mb=50)

    def test_render_returns_none_when_no_file_uploaded(self) -> None:
        with patch("src.ui.components.upload_widget.st.file_uploader", return_value=None):
            result = self.widget.render()
        assert result is None

    def test_valid_csv(self) -> None:
        fake = _FakeUploadedFile(
            "test.csv",
            b"Date,Description,Amount\n2024-01-01,Coffee,-50\n",
        )
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.success") as mock_success,
        ):
            result = self.widget.render()

        assert isinstance(result, UploadResult)
        assert result.status == UploadStatus.VALID
        assert result.is_valid is True
        assert result.uploaded_file is fake
        assert result.detected_format == "csv"
        assert result.encoding == "utf-8-sig"
        assert result.row_count_preview == 2
        assert fake.tell() == 0
        mock_success.assert_called_once()

    def test_valid_cp1252_csv_detected(self) -> None:
        content = "Date,Description,Amount\n2024-01-01,Café €50,-50\n".encode("cp1252")
        fake = _FakeUploadedFile("statement.csv", content)
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.success"),
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.VALID
        assert result.encoding == "cp1252"
        assert fake.tell() == 0

    def test_empty_zero_byte_file(self) -> None:
        fake = _FakeUploadedFile("empty.csv", b"")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.warning") as mock_warning,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.EMPTY
        assert result.is_valid is False
        assert result.uploaded_file is None
        assert fake.tell() == 0
        mock_warning.assert_called_once()

    def test_wrong_extension_rejected(self) -> None:
        fake = _FakeUploadedFile("test.exe", b"MZ\x90\x00")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.error") as mock_error,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.WRONG_TYPE
        assert result.is_valid is False
        assert result.uploaded_file is None
        assert result.error_message == "Unsupported extension: .exe"
        assert fake.tell() == 0
        mock_error.assert_called_once()

    def test_binary_file_renamed_to_csv_returns_encoding_error(self) -> None:
        fake = _FakeUploadedFile("fake.csv", b"PK\x03\x04\x14\x00\x06\x00\xff\xfe")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.error") as mock_error,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.ENCODING_ERROR
        assert result.is_valid is False
        assert result.uploaded_file is None
        assert fake.tell() == 0
        mock_error.assert_called_once()

    def test_valid_xlsx_magic_bytes(self) -> None:
        fake = _FakeUploadedFile("statement.xlsx", b"PK\x03\x04\x14\x00\x06\x00")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.success"),
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.VALID
        assert result.is_valid is True
        assert result.detected_format == "xlsx"
        assert fake.tell() == 0

    def test_invalid_xlsx_returns_structure_error(self) -> None:
        fake = _FakeUploadedFile("broken.xlsx", b"not a zip archive")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.error") as mock_error,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.STRUCTURE_ERROR
        assert result.is_valid is False
        assert "missing ZIP header" in (result.error_message or "")
        assert fake.tell() == 0
        mock_error.assert_called_once()

    def test_valid_pdf_magic_bytes(self) -> None:
        fake = _FakeUploadedFile("statement.pdf", b"%PDF-1.4\n%fake-pdf-body")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.success"),
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.VALID
        assert result.is_valid is True
        assert result.detected_format == "pdf"
        assert fake.tell() == 0

    def test_invalid_pdf_returns_structure_error(self) -> None:
        fake = _FakeUploadedFile("broken.pdf", b"not a pdf file")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.error") as mock_error,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.STRUCTURE_ERROR
        assert result.is_valid is False
        assert "missing %PDF- header" in (result.error_message or "")
        assert fake.tell() == 0
        mock_error.assert_called_once()

    def test_too_large_file_rejected_before_reading(self) -> None:
        fake = _FakeUploadedFile("huge.csv", b"Header\nRow\n", size_override=60_000_000)
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.error") as mock_error,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.TOO_LARGE
        assert result.is_valid is False
        assert result.uploaded_file is None
        assert fake.tell() == 0
        mock_error.assert_called_once()

    def test_single_line_csv_returns_structure_error(self) -> None:
        fake = _FakeUploadedFile("header_only.csv", b"Header only\n")
        with (
            patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake),
            patch("src.ui.components.upload_widget.st.error") as mock_error,
        ):
            result = self.widget.render()

        assert result is not None
        assert result.status == UploadStatus.STRUCTURE_ERROR
        assert result.is_valid is False
        assert result.row_count_preview == 1
        assert fake.tell() == 0
        mock_error.assert_called_once()

    def test_file_pointer_reset_even_when_read_raises(self) -> None:
        fake = _FakeUploadedFile("boom.csv", b"Date,Amt\n2024-01-01,10\n")
        fake.seek(5)

        def _failing_read(_size: int = -1) -> bytes:
            raise OSError("disk read failure")

        with patch.object(fake, "read", side_effect=_failing_read):
            with patch("src.ui.components.upload_widget.st.file_uploader", return_value=fake):
                with pytest.raises(OSError, match="disk read failure"):
                    self.widget.render()

        assert fake.tell() == 0
