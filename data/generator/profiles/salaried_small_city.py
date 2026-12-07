"""Salaried Tier-2/small-city profile with moderate income and grocery focus."""

from __future__ import annotations

from decimal import Decimal

from data.generator.generate_synthetic_data import GenerationProfile

PROFILE = GenerationProfile(
    name="salaried_small_city",
    months=12,
    monthly_income=Decimal("45000"),
    income_day=1,
    expense_variance=0.12,
    upi_share=0.45,
    pos_share=0.10,
    neft_share=0.25,
    nach_share=0.20,
    include_refunds=True,
    include_internal_transfers=True,
    include_preamble=True,
    date_format="%d/%m/%Y",
    include_bom=True,
    seed=42,
    irregular_income=False,
    category_weights={
        "GROCERIES": 2.5,
        "HEALTHCARE": 1.2,
        "TRANSPORT": 1.2,
        "DINING": 1.0,
        "SHOPPING": 0.5,
        "ENTERTAINMENT": 0.6,
    },
)
