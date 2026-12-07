"""Pre-configured synthetic Indian bank statement generation profiles."""

from __future__ import annotations

from .freelancer import PROFILE as FREELANCER_PROFILE
from .salaried_small_city import PROFILE as SALARIED_SMALL_CITY_PROFILE
from .salaried_urban import PROFILE as SALARIED_URBAN_PROFILE

PROFILES = {
    "salaried_urban": SALARIED_URBAN_PROFILE,
    "salaried_small_city": SALARIED_SMALL_CITY_PROFILE,
    "freelancer": FREELANCER_PROFILE,
}

__all__ = [
    "FREELANCER_PROFILE",
    "PROFILES",
    "SALARIED_SMALL_CITY_PROFILE",
    "SALARIED_URBAN_PROFILE",
]
