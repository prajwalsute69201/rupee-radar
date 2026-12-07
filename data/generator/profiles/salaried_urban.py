"""Salaried metro/urban user profile with high UPI, dining, and shopping share."""

from __future__ import annotations

from decimal import Decimal

from data.generator.generate_synthetic_data import GenerationProfile

PROFILE = GenerationProfile(
    name="salaried_urban",
    months=12,
    monthly_income=Decimal("85000"),
    income_day=1,
    expense_variance=0.15,
    upi_share=0.55,
    pos_share=0.20,
    neft_share=0.10,
    nach_share=0.15,
    include_refunds=True,
    include_internal_transfers=True,
    include_preamble=True,
    date_format="%d/%m/%Y",
    include_bom=True,
    seed=42,
    irregular_income=False,
    category_weights={
        "DINING": 2.2,
        "SHOPPING": 1.8,
        "TRANSPORT": 1.4,
        "GROCERIES": 1.2,
        "ENTERTAINMENT": 1.0,
        "HEALTHCARE": 0.6,
    },
)
