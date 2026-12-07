"""Synthetic Indian bank statement generator package."""

from __future__ import annotations

from .generate_synthetic_data import (
    GeneratedStatement,
    GenerationProfile,
    generate_statement,
)

__all__ = [
    "GeneratedStatement",
    "GenerationProfile",
    "generate_statement",
]
