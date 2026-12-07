"""Legal and regulatory disclaimers package for RupeeRadar.

Exposes canonical, versioned disclosures covering SEBI registration status,
market risk warnings, educational-only boundaries, AI/LLM usage, DPDP Act 2023
processing notices, accuracy expectations, and recurring projection estimates.
"""

from __future__ import annotations

from .disclaimers import Disclaimer, DisclaimerRegistry, DisclaimerType

__all__ = [
    "Disclaimer",
    "DisclaimerRegistry",
    "DisclaimerType",
]
