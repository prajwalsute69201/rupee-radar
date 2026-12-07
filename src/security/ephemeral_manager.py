"""Ephemeral lifecycle manager for bounded in-memory handling of sensitive data.

Provides context-managed scoping (:class:`SensitiveScope`, :class:`EphemeralManager`)
to enforce DPDP Act 2023 storage-limitation discipline at runtime. Raw bank
narrations or unredacted inputs stay confined within an explicit scope, are
scrubbed via :class:`~src.security.pii_scrubber.PIIScrubber`, and have their
local references cleared unconditionally on scope exit.

Design Philosophy & Limitations
-------------------------------
- **Lifecycle discipline, not byte-level wiping:** Python ``str`` objects are
  immutable and ``ctypes.memset`` tricks are unsafe and version-dependent across
  Python runtimes. ``clear()`` overwrites dictionary slot values with ``None``
  and empties the mapping so CPython reference counting can reclaim objects
  promptly without accidental retention.
- **No forced ``gc.collect()`` on exit:** Calling ``gc.collect()`` on every
  transaction or batch scope exit degrades throughput severely. Reference removal
  suffices for CPython refcounting; callers that require deterministic cycle
  collection can invoke ``gc.collect()`` explicitly outside hot loops.
- **Raw in, scrubbed out:** :meth:`SensitiveScope.scrub_and_get` is the primary
  escape hatch so only :class:`~src.security.pii_scrubber.ScrubResult` (which
  never stores original values) leaves the scope. :meth:`SensitiveScope.get`
  exists only for rare cases where raw input is required inside the block.
- **Single-threaded scope state:** :class:`SensitiveScope` is intentionally not
  thread-safe; concurrent callers must use separate scopes or external locking.
  :class:`EphemeralManager` is stateless after construction.

Pipeline Integration Contract
-----------------------------
Parser integration (Tasks 1.3-1.5)::

    with ephemeral_manager.scope(f"parse:{filename}") as scope:
        scope.store("raw", raw_row)
        scrub_result = scope.scrub_and_get("raw")
        transaction = Transaction(description=scrub_result.text, ...)
    # raw_row reference dropped; GC can reclaim

LLM prompt integration (Tasks 3.5, 6.3)::

    with ephemeral_manager.scope("llm_prompt") as scope:
        scope.store("prompt", prompt_text)
        response = client.models.generate_content(...)
    # local prompt_text reference dropped; provider retention is governed
    # separately by store=False and paid-tier API configuration
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Any

from pydantic import BaseModel, ConfigDict

from .pii_scrubber import PIIScrubber, ScrubResult

logger = logging.getLogger(__name__)


class EphemeralResult(BaseModel):
    """Immutable lifecycle audit summary for a :class:`SensitiveScope`.

    Stores only operational metadata (label, counts, and duration) with zero
    sensitive values for DPDP Act 2023 compliance auditing.
    """

    model_config = ConfigDict(frozen=True)

    label: str
    key_count: int
    scrubbed: bool
    redaction_count: int
    duration_ms: float


class SensitiveScope:
    """Bounded in-memory container for raw or partially cleaned sensitive data.

    Can be used directly as a context manager or obtained via
    :meth:`EphemeralManager.scope`. Calling :meth:`clear` removes all references
    held by the scope, and :meth:`__exit__` invokes :meth:`clear` unconditionally
    on both normal exit and exceptions.
    """

    def __init__(
        self,
        label: str,
        *,
        scrubber: PIIScrubber | None = None,
        log_clears: bool = True,
    ) -> None:
        """Initialize an ephemeral scope.

        Args:
            label: Human-readable identifier for audit logging (must not contain PII).
            scrubber: Optional :class:`PIIScrubber` instance; creates a default
                scrubber when omitted.
            log_clears: Whether to emit a ``DEBUG`` log line on scope exit with
                only the label and cleared key count.
        """
        self._label = label
        self._scrubber = scrubber if scrubber is not None else PIIScrubber()
        self._log_clears = log_clears
        self._data: dict[str, Any] = {}
        self._start_time: float = time.perf_counter()
        self._cleared: bool = False
        self._cleared_key_count: int = 0
        self._cleared_duration_ms: float | None = None
        self._scrubbed: bool = False
        self._redaction_count: int = 0

    @property
    def label(self) -> str:
        """Return the scope label."""
        return self._label

    def __enter__(self) -> SensitiveScope:
        """Enter the scope, recording the start timestamp."""
        if self._cleared:
            raise RuntimeError("Scope has been cleared")
        self._start_time = time.perf_counter()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Unconditionally clear stored references and optionally log audit metadata."""
        cleared_count = self.clear()
        if self._log_clears:
            logger.debug("Scope '%s' cleared (%d keys)", self._label, cleared_count)

    def store(self, key: str, value: Any) -> None:
        """Store a sensitive value inside the scope until exit or :meth:`clear`.

        Raises:
            RuntimeError: If the scope has already been cleared.
        """
        if self._cleared:
            raise RuntimeError("Scope has been cleared")
        self._data[key] = value

    def get(self, key: str) -> Any:
        """Retrieve a stored raw value from the scope.

        Use sparingly; prefer :meth:`scrub_and_get` so raw values do not escape.

        Raises:
            RuntimeError: If the scope has already been cleared.
            KeyError: If ``key`` is not present in the scope.
        """
        if self._cleared:
            raise RuntimeError("Scope has been cleared")
        return self._data[key]

    def scrub_and_get(self, key: str) -> ScrubResult:
        """Scrub a stored string value via :class:`PIIScrubber` and return the result.

        The raw value remains isolated in internal storage until scope exit;
        only the irreversible :class:`ScrubResult` should escape the ``with`` block.

        Raises:
            RuntimeError: If the scope has already been cleared.
            KeyError: If ``key`` is not present in the scope.
            ValueError: If the stored value is not a ``str``.
        """
        if self._cleared:
            raise RuntimeError("Scope has been cleared")
        value = self._data[key]
        if not isinstance(value, str):
            raise ValueError("scrub_and_get requires a string value")

        result = self._scrubber.scrub(value)
        self._scrubbed = True
        self._redaction_count += result.redaction_count
        return result

    def clear(self) -> int:
        """Drop all stored references in an idempotent, ``gc.collect()``-free manner.

        Overwrites dict entries with ``None`` before clearing the mapping so
        CPython refcounting can reclaim unreferenced values promptly. Subsequent
        calls are safe no-ops preserving the originally cleared key count.

        Returns:
            Number of keys cleared on the first call.
        """
        if self._cleared:
            return self._cleared_key_count

        key_count = len(self._data)
        self._cleared_duration_ms = (time.perf_counter() - self._start_time) * 1000.0
        for key in list(self._data):
            self._data[key] = None
        self._data.clear()
        self._cleared = True
        self._cleared_key_count = key_count
        return key_count

    def snapshot(self) -> EphemeralResult:
        """Capture an immutable audit summary of this scope's lifecycle.

        Typically called inside the ``with`` block right before exit; also safe
        to call after :meth:`clear`, preserving the cleared key count and duration.
        """
        if self._cleared:
            key_count = self._cleared_key_count
            duration_ms = (
                self._cleared_duration_ms if self._cleared_duration_ms is not None else 0.0
            )
        else:
            key_count = len(self._data)
            duration_ms = (time.perf_counter() - self._start_time) * 1000.0

        return EphemeralResult(
            label=self._label,
            key_count=key_count,
            scrubbed=self._scrubbed,
            redaction_count=self._redaction_count,
            duration_ms=duration_ms,
        )


class EphemeralManager:
    """Stateless factory and orchestrator for ephemeral sensitive scopes."""

    def __init__(
        self,
        *,
        scrubber: PIIScrubber | None = None,
        log_clears: bool = True,
    ) -> None:
        """Configure an ephemeral lifecycle manager.

        Args:
            scrubber: Shared :class:`PIIScrubber` wired into created scopes.
                Defaults to a fresh :class:`PIIScrubber` instance.
            log_clears: Whether exited scopes emit a ``DEBUG`` audit log with
                label and cleared key count.
        """
        self._scrubber = scrubber if scrubber is not None else PIIScrubber()
        self._log_clears = log_clears

    @property
    def scrubber(self) -> PIIScrubber:
        """Return the configured :class:`PIIScrubber` instance."""
        return self._scrubber

    @property
    def log_clears(self) -> bool:
        """Return whether scope clears are logged at ``DEBUG`` level."""
        return self._log_clears

    @contextmanager
    def scope(self, label: str) -> Iterator[SensitiveScope]:
        """Yield a :class:`SensitiveScope` and guarantee cleanup on exit.

        Nested scopes are independent; callers are responsible for ordering.

        Args:
            label: Human-readable scope name for audit logs and snapshots.

        Yields:
            Active :class:`SensitiveScope` wired to this manager's scrubber.
        """
        with SensitiveScope(
            label,
            scrubber=self._scrubber,
            log_clears=self._log_clears,
        ) as active_scope:
            yield active_scope

    def wrap(self, label: str, value: Any) -> ScrubResult:
        """Store a single value in a transient scope, scrub it, and discard the raw copy.

        Args:
            label: Scope label for audit logging.
            value: Raw string value to scrub within the transient scope.

        Returns:
            :class:`ScrubResult` containing only scrubbed text and counts.

        Raises:
            ValueError: If ``value`` is not a ``str``.
        """
        with self.scope(label) as active_scope:
            active_scope.store("value", value)
            return active_scope.scrub_and_get("value")
