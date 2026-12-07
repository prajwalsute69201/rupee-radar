"""Security and privacy compliance package for RupeeRadar.

Provides deterministic, DPDP Act 2023-compliant PII scrubbing and ephemeral
in-memory lifecycle management for Indian bank transaction narrations,
free-text descriptions, and structured log payloads.
"""

from __future__ import annotations

from .ephemeral_manager import EphemeralManager, EphemeralResult, SensitiveScope
from .pii_scrubber import PIIPattern, PIIScrubber, ScrubResult

__all__ = [
    "EphemeralManager",
    "EphemeralResult",
    "PIIPattern",
    "PIIScrubber",
    "ScrubResult",
    "SensitiveScope",
]
