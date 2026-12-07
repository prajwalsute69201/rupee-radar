"""Freelancer profile with irregular NEFT consulting credits and higher transfers."""

from __future__ import annotations

from decimal import Decimal

from data.generator.generate_synthetic_data import GenerationProfile

PROFILE = GenerationProfile(
    name="freelancer",
    months=12,
    monthly_income=Decimal("90000"),
    income_day=1,
    expense_variance=0.25,
    upi_share=0.65,
    pos_share=0.05,
    neft_share=0.20,
    nach_share=0.10,
    include_refunds=True,
    include_internal_transfers=True,
    include_preamble=True,
    date_format="%d/%m/%Y",
    include_bom=True,
    seed=42,
    irregular_income=True,
    category_weights={
        "DINING": 1.6,
        "TRANSPORT": 1.4,
        "GROCERIES": 1.4,
        "SHOPPING": 1.3,
        "ENTERTAINMENT": 1.1,
        "HEALTHCARE": 0.8,
    },
)
