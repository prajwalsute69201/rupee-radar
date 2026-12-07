"""Unit tests for the ephemeral lifecycle manager (DPDP Act 2023 runtime scoping)."""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest

from src.security import (
    EphemeralManager,
    EphemeralResult,
    PIIScrubber,
    ScrubResult,
    SensitiveScope,
)


class TestEphemeralManagerAndScope:
    """Lifecycle scoping, cleanup guarantees, audit snapshots, and safety checks."""

    def setup_method(self) -> None:
        self.manager = EphemeralManager()

    def test_basic_scope_store_and_scrub_and_get(self) -> None:
        raw = "UPI/P2M/123456/swiggy@okaxis/Order"
        with self.manager.scope("parse_row") as scope:
            scope.store("desc", raw)
            result = scope.scrub_and_get("desc")

        assert isinstance(result, ScrubResult)
        assert result.text == "UPI/P2M/123456/[REDACTED_UPI]/Order"
        assert result.redaction_count == 1
        assert "swiggy@okaxis" not in result.text

    def test_scope_clears_on_exit_and_get_raises_runtime_error(self) -> None:
        with self.manager.scope("txn") as scope:
            scope.store("key", "secret@ybl")
            assert scope.get("key") == "secret@ybl"

        with pytest.raises(RuntimeError, match="Scope has been cleared"):
            scope.get("key")

        with pytest.raises(RuntimeError, match="Scope has been cleared"):
            scope.scrub_and_get("key")

        with pytest.raises(RuntimeError, match="Scope has been cleared"):
            scope.store("another", "val")

    def test_exception_inside_scope_still_clears_references(self) -> None:
        captured_scope: SensitiveScope | None = None
        with pytest.raises(ValueError, match="boom"):
            with self.manager.scope("failing_txn") as scope:
                captured_scope = scope
                scope.store("raw", "PAN ABCDE1234F")
                raise ValueError("boom")

        assert captured_scope is not None
        with pytest.raises(RuntimeError, match="Scope has been cleared"):
            captured_scope.get("raw")

    def test_wrap_convenience_returns_scrubbed_result_without_raw_value(self) -> None:
        result = self.manager.wrap("test", "user@ybl")
        assert result.text == "[REDACTED_UPI]"
        assert result.redaction_count == 1
        assert result.redacted_types == {"UPI_VPA": 1}
        assert "user@ybl" not in result.text

    def test_snapshot_captures_audit_metadata(self) -> None:
        with self.manager.scope("txn") as scope:
            scope.store("desc", "UPI swiggy@okaxis IFSC HDFC0001234")
            scope.store("amount_note", "SWIGGY ORDER")
            result = scope.scrub_and_get("desc")
            audit = scope.snapshot()

        assert isinstance(audit, EphemeralResult)
        assert audit.label == "txn"
        assert audit.key_count == 2
        assert audit.scrubbed is True
        assert audit.redaction_count == result.redaction_count == 2
        assert audit.duration_ms >= 0.0

        # Snapshot remains valid and preserves cleared key_count after exit
        post_exit_audit = scope.snapshot()
        assert post_exit_audit.key_count == 2
        assert post_exit_audit.redaction_count == 2

    def test_empty_scope_snapshot_and_exit(self) -> None:
        with self.manager.scope("empty") as scope:
            audit = scope.snapshot()

        assert audit.label == "empty"
        assert audit.key_count == 0
        assert audit.scrubbed is False
        assert audit.redaction_count == 0
        assert audit.duration_ms >= 0.0

    def test_non_string_scrub_and_get_raises_value_error(self) -> None:
        with self.manager.scope("numeric") as scope:
            scope.store("n", 123)
            assert scope.get("n") == 123
            with pytest.raises(ValueError, match="requires a string value"):
                scope.scrub_and_get("n")

        with pytest.raises(RuntimeError, match="Scope has been cleared"):
            scope.get("n")

    def test_idempotent_clear(self) -> None:
        scope = SensitiveScope("manual", scrubber=PIIScrubber())
        scope.store("a", "user@ybl")
        scope.store("b", "HDFC0001234")

        first_count = scope.clear()
        second_count = scope.clear()

        assert first_count == 2
        assert second_count == 2
        assert scope.snapshot().key_count == 2

    def test_logging_safety_never_logs_raw_values(self, caplog: pytest.LogCaptureFixture) -> None:
        raw_secret = "SECRET_UPI_user99@okaxis_PAN_ABCDE1234F"
        with caplog.at_level(logging.DEBUG, logger="src.security.ephemeral_manager"):
            with self.manager.scope("audit_scope") as scope:
                scope.store("narration", raw_secret)
                _ = scope.scrub_and_get("narration")

        assert raw_secret not in caplog.text
        assert "user99@okaxis" not in caplog.text
        assert "ABCDE1234F" not in caplog.text
        assert "audit_scope" in caplog.text
        assert "1 keys" in caplog.text

    def test_log_clears_false_suppresses_clear_log(self, caplog: pytest.LogCaptureFixture) -> None:
        quiet_manager = EphemeralManager(log_clears=False)
        with caplog.at_level(logging.DEBUG, logger="src.security.ephemeral_manager"):
            quiet_manager.wrap("quiet_scope", "user@ybl")

        assert "quiet_scope" not in caplog.text

    def test_no_gc_collect_called_inside_clear(self) -> None:
        with patch("gc.collect") as mock_collect:
            with self.manager.scope("perf_scope") as scope:
                scope.store("desc", "user@ybl")
                _ = scope.scrub_and_get("desc")
            scope.clear()

        mock_collect.assert_not_called()

    def test_nested_scopes_are_independent(self) -> None:
        with self.manager.scope("outer") as outer:
            outer.store("k", "user@ybl")
            with self.manager.scope("inner") as inner:
                inner.store("k", "HDFC0001234")
                inner_res = inner.scrub_and_get("k")
                assert inner_res.text == "[REDACTED_IFSC]"

            with pytest.raises(RuntimeError, match="Scope has been cleared"):
                inner.get("k")

            # Outer scope remains intact until outer exits
            assert outer.scrub_and_get("k").text == "[REDACTED_UPI]"

        with pytest.raises(RuntimeError, match="Scope has been cleared"):
            outer.get("k")
