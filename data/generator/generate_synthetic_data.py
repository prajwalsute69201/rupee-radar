"""Reproducible synthetic Indian bank statement generator (CSV & optional XLSX).

Generates deterministic, PII-free bank statement fixtures spanning 1-24 months
across realistic Indian payment rails (UPI, POS, NEFT, NACH mandates, refunds,
and paired internal transfers) along with ground-truth ``expected_categories``
counts for categorizer accuracy benchmarking and CI parser testing.

Design Notes
------------
- **Standalone:** Zero imports from ``src/parsers/`` or pipeline modules so the
  generator can run independently to produce CI fixtures.
- **Pure generation:** :func:`generate_statement` returns a
  :class:`GeneratedStatement` string payload without touching the filesystem;
  the CLI entrypoint handles disk writes.
- **Deterministic seeding:** Uses a local ``random.Random(profile.seed)``
  instance rather than global ``random.seed()`` so concurrent callers or test
  order cannot affect output.

CI & Benchmarking Usage
-----------------------
Regenerate committed CI fixtures deterministically::

    python data/generator/generate_synthetic_data.py \\
        --profile salaried_urban --months 12 --seed 42 \\
        --output data/synthetic/salaried_urban.csv
"""

from __future__ import annotations

import argparse
import calendar
import csv
import importlib
import io
import random
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_UPI_PSPS: tuple[str, ...] = ("ybl", "okaxis", "paytm", "ibl")
_UMRN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"

# Curated generic brand pool: (merchant_name, expected_category, default_rail)
MERCHANTS: tuple[tuple[str, str, str], ...] = (
    ("SWIGGY", "DINING", "UPI"),
    ("ZOMATO", "DINING", "UPI"),
    ("BIGBASKET", "GROCERIES", "UPI"),
    ("DMART", "GROCERIES", "POS"),
    ("AMAZON", "SHOPPING", "UPI"),
    ("FLIPKART", "SHOPPING", "UPI"),
    ("UBER", "TRANSPORT", "UPI"),
    ("OLA", "TRANSPORT", "UPI"),
    ("NETFLIX", "ENTERTAINMENT", "UPI"),
    ("SPOTIFY", "ENTERTAINMENT", "UPI"),
    ("APOLLO PHARMACY", "HEALTHCARE", "POS"),
    ("IRCTC", "TRANSPORT", "UPI"),
    ("PETROL PUMP", "TRANSPORT", "POS"),
    ("STARBUCKS", "DINING", "POS"),
)

_CATEGORY_AMOUNT_RANGES: dict[str, tuple[int, int]] = {
    "DINING": (150, 1500),
    "GROCERIES": (300, 3000),
    "SHOPPING": (500, 8000),
    "TRANSPORT": (50, 800),
    "ENTERTAINMENT": (99, 999),
    "HEALTHCARE": (100, 2500),
}

_RAIL_DISCRETIONARY_MIN_TOTAL = 1e-9


class GenerationProfile(BaseModel):
    """Configuration defining a synthetic Indian bank statement scenario."""

    model_config = ConfigDict(frozen=True)

    name: str
    months: int = Field(default=12, ge=1, le=24)
    monthly_income: Decimal = Decimal("85000")
    income_day: int = Field(default=1, ge=1, le=28)
    expense_variance: float = Field(default=0.15, ge=0.0, le=1.0)
    upi_share: float = Field(default=0.55, ge=0.0, le=1.0)
    pos_share: float = Field(default=0.20, ge=0.0, le=1.0)
    neft_share: float = Field(default=0.10, ge=0.0, le=1.0)
    nach_share: float = Field(default=0.15, ge=0.0, le=1.0)
    include_refunds: bool = True
    include_internal_transfers: bool = True
    include_preamble: bool = True
    date_format: str = "%d/%m/%Y"
    include_bom: bool = True
    seed: int = 42
    irregular_income: bool = False
    category_weights: dict[str, float] | None = None

    @model_validator(mode="after")
    def validate_rail_shares(self) -> Self:
        """Ensure payment rail shares sum to 1.0 within floating-point tolerance."""
        total = self.upi_share + self.pos_share + self.neft_share + self.nach_share
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"upi_share + pos_share + neft_share + nach_share must sum to 1.0 (got {total:.4f})"
            )
        return self


class GeneratedStatement(BaseModel):
    """Immutable output of synthetic bank statement generation."""

    model_config = ConfigDict(frozen=True)

    profile_name: str
    csv_content: str
    row_count: int
    transaction_types: dict[str, int]
    recurring_merchants: list[str]
    expected_categories: dict[str, int]
    date_format: str


@dataclass(frozen=True, slots=True)
class _SyntheticRow:
    """Internal pre-serialization row representation."""

    txn_date: date
    description: str
    amount: Decimal
    account: str
    rail: str
    merchant: str | None
    expected_category: str | None


def _quantize_rupees(raw_amount: float) -> Decimal:
    """Round a float amount to 2 decimal places using ROUND_HALF_UP, clamped >= 1."""
    val = Decimal(str(raw_amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return max(val, Decimal("1.00"))


def _clamped_month_date(year: int, month: int, desired_day: int) -> date:
    """Return a valid calendar date clamping day to the month's actual length."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(1, desired_day), last_day))


def _month_sequence(end_date: date, months: int) -> list[tuple[int, int]]:
    """Return ``months`` chronological ``(year, month)`` tuples ending at ``end_date``."""
    result: list[tuple[int, int]] = []
    year, month = end_date.year, end_date.month
    for _ in range(months):
        result.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    result.reverse()
    return result


def _generate_umrn(rng: random.Random, bank_prefix: str = "HDFC") -> str:
    """Generate a deterministic 20-character alphanumeric NACH UMRN."""
    suffix = "".join(rng.choice(_UMRN_ALPHABET) for _ in range(20 - len(bank_prefix)))
    return f"{bank_prefix}{suffix}"


def _pick_discretionary_rail(rng: random.Random, profile: GenerationProfile) -> str:
    """Select UPI, POS, or NEFT weighted by profile discretionary rail shares."""
    total = profile.upi_share + profile.pos_share + profile.neft_share
    if total <= _RAIL_DISCRETIONARY_MIN_TOTAL:
        return "UPI"
    roll = rng.random() * total
    if roll < profile.upi_share:
        return "UPI"
    if roll < profile.upi_share + profile.pos_share:
        return "POS"
    return "NEFT"


def _pick_merchant(
    rng: random.Random,
    profile: GenerationProfile,
) -> tuple[str, str, str]:
    """Select a merchant weighted by optional profile category weights."""
    if not profile.category_weights:
        return rng.choice(MERCHANTS)

    weights = [profile.category_weights.get(cat, 1.0) for _, cat, _ in MERCHANTS]
    if sum(weights) <= 0:
        return rng.choice(MERCHANTS)
    return rng.choices(MERCHANTS, weights=weights, k=1)[0]


def _format_discretionary_narration(
    rng: random.Random,
    merchant: str,
    rail: str,
) -> str:
    """Build a realistic Indian bank narration for UPI, POS, or NEFT."""
    if rail == "UPI":
        rrn = rng.randint(100_000_000_000, 999_999_999_999)
        handle = merchant.lower().replace(" ", "")
        psp = rng.choice(_UPI_PSPS)
        return f"UPI/P2M/{rrn}/{handle}@{psp}/Order"
    if rail == "POS":
        auth = rng.randint(1000, 9999)
        return f"POS DEBIT VISA {auth:04d} {merchant}"
    return f"NEFT DR:HDFC0001234 {merchant} PAYMENT"


def generate_statement(
    profile: GenerationProfile,
    *,
    reference_date: date | None = None,
) -> GeneratedStatement:
    """Generate a deterministic synthetic Indian bank statement for ``profile``.

    Args:
        profile: Scenario configuration and seed.
        reference_date: Optional anchor end date (defaults to ``date.today()``).

    Returns:
        :class:`GeneratedStatement` containing CSV content and ground-truth stats.
    """
    rng = random.Random(profile.seed)
    end_date = reference_date if reference_date is not None else date.today()
    # Approximation documented in contract: start = end - months * 30 days.
    start_date = end_date - timedelta(days=profile.months * 30)
    months_list = _month_sequence(end_date, profile.months)

    # Consistent 20-char UMRNs across all months so Task 4.1/4.2 detects recurrence.
    lic_umrn = _generate_umrn(rng, "HDFC")
    sip_umrn = _generate_umrn(rng, "ICIC")
    airtel_umrn = _generate_umrn(rng, "SBIN")
    bescom_umrn = _generate_umrn(rng, "AXIS")

    rows: list[_SyntheticRow] = []
    shopping_candidates: list[_SyntheticRow] = []

    for year, month in months_list:
        month_abbr = date(year, month, 1).strftime("%b").upper()
        last_day = calendar.monthrange(year, month)[1]

        # 1. Fixed income (salaried) or irregular consulting credits (freelancer)
        if profile.irregular_income:
            credit_count = rng.randint(2, 5)
            for idx in range(credit_count):
                c_day = rng.randint(1, last_day)
                c_amount = _quantize_rupees(float(profile.monthly_income) * rng.uniform(0.25, 0.75))
                rows.append(
                    _SyntheticRow(
                        txn_date=_clamped_month_date(year, month, c_day),
                        description=f"NEFT CR:CLIENT{idx + 1:02d} CONSULTING INVOICE {month_abbr}",
                        amount=c_amount,
                        account="primary",
                        rail="NEFT",
                        merchant=None,
                        expected_category=None,
                    )
                )
        else:
            sal_amount = profile.monthly_income.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rows.append(
                _SyntheticRow(
                    txn_date=_clamped_month_date(year, month, profile.income_day),
                    description=f"NEFT CR:HDFCBANK SALARY CREDIT {month_abbr}",
                    amount=sal_amount,
                    account="primary",
                    rail="NEFT",
                    merchant=None,
                    expected_category=None,
                )
            )

        # 2. Fixed recurring rent & NACH mandates
        rent_amt = -(profile.monthly_income * Decimal("0.20")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        rows.append(
            _SyntheticRow(
                txn_date=_clamped_month_date(year, month, 5),
                description="NEFT DR:HDFC0001234 LANDLORD NAME RENT",
                amount=rent_amt,
                account="primary",
                rail="NEFT",
                merchant="LANDLORD",
                expected_category="RENT",
            )
        )

        rows.append(
            _SyntheticRow(
                txn_date=_clamped_month_date(year, month, 7),
                description=f"NACH DR {sip_umrn} HDFC MUTUAL FUND SIP",
                amount=Decimal("-5000.00"),
                account="primary",
                rail="NACH",
                merchant="HDFC MUTUAL FUND",
                expected_category="SAVINGS",
            )
        )

        rows.append(
            _SyntheticRow(
                txn_date=_clamped_month_date(year, month, 10),
                description=f"NACH DR {lic_umrn} LIC OF INDIA PREMIUM",
                amount=Decimal("-1500.00"),
                account="primary",
                rail="NACH",
                merchant="LIC OF INDIA",
                expected_category="SAVINGS",
            )
        )

        airtel_amt = -_quantize_rupees(400.0 + rng.uniform(-50.0, 200.0))
        rows.append(
            _SyntheticRow(
                txn_date=_clamped_month_date(year, month, 15),
                description=f"NACH DR {airtel_umrn} AIRTEL POSTPAID",
                amount=airtel_amt,
                account="primary",
                rail="NACH",
                merchant="AIRTEL",
                expected_category="UTILITIES",
            )
        )

        bescom_amt = -_quantize_rupees(800.0 + rng.uniform(-300.0, 1200.0))
        rows.append(
            _SyntheticRow(
                txn_date=_clamped_month_date(year, month, 18),
                description=f"NACH DR {bescom_umrn} BESCOM ELECTRICITY",
                amount=bescom_amt,
                account="primary",
                rail="NACH",
                merchant="BESCOM",
                expected_category="UTILITIES",
            )
        )

        # 3. Discretionary spending (25-55 txns/month -> >400 rows over 12 months)
        disc_count = rng.randint(25, 55)
        for _ in range(disc_count):
            merchant, category, _default_rail = _pick_merchant(rng, profile)
            rail = _pick_discretionary_rail(rng, profile)
            low, high = _CATEGORY_AMOUNT_RANGES[category]
            base_amt = rng.uniform(low, high)
            jitter = 1.0 + rng.uniform(-profile.expense_variance, profile.expense_variance)
            amt = -_quantize_rupees(base_amt * jitter)
            txn_date = _clamped_month_date(year, month, rng.randint(1, last_day))
            narration = _format_discretionary_narration(rng, merchant, rail)

            row = _SyntheticRow(
                txn_date=txn_date,
                description=narration,
                amount=amt,
                account="primary",
                rail=rail,
                merchant=merchant,
                expected_category=category,
            )
            rows.append(row)
            if category == "SHOPPING":
                shopping_candidates.append(row)

        # 4. Paired internal transfer once per month
        if profile.include_internal_transfers:
            transfer_day = rng.randint(1, last_day)
            t_out_date = _clamped_month_date(year, month, transfer_day)
            t_in_date = min(t_out_date + timedelta(days=rng.randint(0, 1)), end_date)
            rows.append(
                _SyntheticRow(
                    txn_date=t_out_date,
                    description="NEFT DR:SELF TRANSFER TO WALLET",
                    amount=Decimal("-5000.00"),
                    account="savings",
                    rail="NEFT",
                    merchant=None,
                    expected_category=None,
                )
            )
            rows.append(
                _SyntheticRow(
                    txn_date=t_in_date,
                    description="NEFT CR:SELF TRANSFER FROM SAVINGS",
                    amount=Decimal("5000.00"),
                    account="wallet",
                    rail="NEFT",
                    merchant=None,
                    expected_category=None,
                )
            )

    # 5. Refunds (~6% of SHOPPING transactions, at least 3 when sufficient shopping exists)
    if profile.include_refunds and shopping_candidates:
        target_refunds = max(
            min(3, len(shopping_candidates)), round(len(shopping_candidates) * 0.06)
        )
        chosen_purchases = rng.sample(shopping_candidates, k=target_refunds)
        for purchase in chosen_purchases:
            refund_date = min(purchase.txn_date + timedelta(days=rng.randint(3, 20)), end_date)
            ref_id = rng.randint(100_000, 999_999)
            rows.append(
                _SyntheticRow(
                    txn_date=refund_date,
                    description=f"REFUND {purchase.merchant} {ref_id}",
                    amount=abs(purchase.amount),
                    account="primary",
                    rail=purchase.rail,
                    merchant=purchase.merchant,
                    expected_category=purchase.expected_category,
                )
            )

    # 6. Deterministic ascending date sort (stable tie-breaker by description & amount)
    rows.sort(key=lambda r: (r.txn_date, r.description, r.amount))

    # 7. Serialize CSV with optional preamble & UTF-8 BOM
    buffer = io.StringIO()
    if profile.include_preamble:
        buffer.write("Account Holder: SYNTHETIC USER\n")
        buffer.write("Account Number: XXXXXXXXXXXX\n")
        buffer.write(f"Statement Period: {start_date.isoformat()} to {end_date.isoformat()}\n")
        buffer.write("\n")

    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(["Date", "Description", "Amount", "Account"])
    for row in rows:
        writer.writerow(
            [
                row.txn_date.strftime(profile.date_format),
                row.description,
                f"{row.amount:.2f}",
                row.account,
            ]
        )

    csv_text = buffer.getvalue()
    if profile.include_bom:
        csv_text = "\ufeff" + csv_text

    # 8. Ground-truth statistics
    rail_counts: Counter[str] = Counter(r.rail for r in rows)
    merchant_counts: Counter[str] = Counter(r.merchant for r in rows if r.merchant is not None)
    category_counts: Counter[str] = Counter(
        r.expected_category for r in rows if r.expected_category is not None
    )
    recurring_merchants = sorted(m for m, cnt in merchant_counts.items() if cnt >= 3)

    return GeneratedStatement(
        profile_name=profile.name,
        csv_content=csv_text,
        row_count=len(rows),
        transaction_types=dict(sorted(rail_counts.items())),
        recurring_merchants=recurring_merchants,
        expected_categories=dict(sorted(category_counts.items())),
        date_format=profile.date_format,
    )


def _write_xlsx_from_csv(csv_content: str, output_path: Path) -> None:
    """Write generated CSV rows into an XLSX workbook using openpyxl."""
    try:
        import openpyxl
    except ImportError as exc:
        raise ImportError(
            "openpyxl is required to export XLSX statements. Install openpyxl>=3.1.2."
        ) from exc

    cleaned = csv_content.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(cleaned))
    wb = openpyxl.Workbook()
    ws = wb.active
    if ws is not None:
        ws.title = "Statement"
        for row in reader:
            ws.append(row)
    wb.save(output_path)


def _load_profile(profile_name: str) -> GenerationProfile:
    """Load a named profile module from ``data.generator.profiles``."""
    valid_profiles = ("salaried_urban", "salaried_small_city", "freelancer")
    if profile_name not in valid_profiles:
        raise ValueError(
            f"Unknown profile '{profile_name}'. Choose from: {', '.join(valid_profiles)}"
        )
    module = importlib.import_module(f"data.generator.profiles.{profile_name}")
    loaded: GenerationProfile = module.PROFILE
    return loaded


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate deterministic synthetic Indian bank statements."
    )
    parser.add_argument(
        "--profile",
        required=True,
        choices=["salaried_urban", "salaried_small_city", "freelancer"],
        help="Named generation profile.",
    )
    parser.add_argument("--months", type=int, default=None, help="Number of months (1-24).")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed.")
    parser.add_argument("--output", required=True, type=Path, help="Output file path.")
    parser.add_argument(
        "--format",
        choices=["csv", "xlsx"],
        default="csv",
        help="Output format (default: csv).",
    )
    parser.add_argument(
        "--include-preamble",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include bank account header preamble rows before CSV header.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for generating synthetic statements."""
    args = _build_arg_parser().parse_args(argv)
    base_profile = _load_profile(args.profile)

    updates: dict[str, object] = {"seed": args.seed}
    if args.months is not None:
        updates["months"] = args.months
    if args.include_preamble is not None:
        updates["include_preamble"] = args.include_preamble

    effective_profile = base_profile.model_copy(update=updates)
    stmt = generate_statement(effective_profile)

    output_path: Path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if args.format == "xlsx":
        _write_xlsx_from_csv(stmt.csv_content, output_path)
    else:
        output_path.write_text(stmt.csv_content, encoding="utf-8")

    top_cats = sorted(stmt.expected_categories.items(), key=lambda kv: kv[1], reverse=True)[:5]
    print(f"Profile: {stmt.profile_name}")
    print(f"Rows generated: {stmt.row_count}")
    print(
        f"Recurring merchants ({len(stmt.recurring_merchants)}): {', '.join(stmt.recurring_merchants)}"
    )
    print(f"Top categories: {', '.join(f'{k}={v}' for k, v in top_cats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
