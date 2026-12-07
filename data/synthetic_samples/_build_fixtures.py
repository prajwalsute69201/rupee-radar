"""Maintainer script to build and validate golden test fixtures in ``data/synthetic_samples/``.

Running this script regenerates all CSV, XLSX, PDF, and companion ``expected/*.json``
golden files deterministically from embedded definitions, then validates each fixture
through the corresponding parser (``CSVParser``, ``XLSXParser``, ``PDFParser``) and
cleaning/categorization pipeline.

Note:
    This is a maintainer tool, not part of CI. Running it overwrites committed
    fixtures; review ``git diff`` before committing regenerated outputs.
"""

from __future__ import annotations

import io
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.categorizers.dictionary_lookup import DictionaryLookup  # noqa: E402
from src.categorizers.rules_engine import CategoryRuleEngine  # noqa: E402
from src.cleaners.narration_cleaner import clean_narration  # noqa: E402
from src.entity_resolution.resolver import MerchantResolver  # noqa: E402
from src.models.transaction import Transaction, TransactionCategory  # noqa: E402
from src.parsers.base import ParseResult  # noqa: E402
from src.parsers.csv_parser import CSVParser  # noqa: E402
from src.parsers.pdf_parser import PDFParser  # noqa: E402
from src.parsers.xlsx_parser import XLSXParser  # noqa: E402

_BASE_DIR = Path(__file__).resolve().parent
_CSV_DIR = _BASE_DIR / "csv"
_XLSX_DIR = _BASE_DIR / "xlsx"
_PDF_DIR = _BASE_DIR / "pdf"
_EXPECTED_DIR = _BASE_DIR / "expected"
_CATEGORIES_YAML = _REPO_ROOT / "config" / "categories.yaml"

CSV_FIXTURES: dict[str, tuple[str, str]] = {
    "simple_valid": (
        "Baseline 5-row statement with signed amounts and single DD/MM/YYYY date format",
        (
            "Date,Description,Amount,Account\n"
            "01/04/2024,NEFT CR:HDFC0001234 SALARY CREDIT APRIL,85000.00,Savings\n"
            "02/04/2024,UPI/P2M/123456789012/swiggy@ybl/Order,-450.00,Savings\n"
            "03/04/2024,POS DEBIT VISA DDA 0423 AMZN MKTP US,-1200.00,Savings\n"
            "04/04/2024,NACH DR HDFC0001234 LIC OF INDIA PREMIUM,-1500.00,Savings\n"
            "05/04/2024,UPI/P2M/987654321098/bigbasket@paytm/Groceries,-2300.00,Savings\n"
        ),
    ),
    "with_preamble": (
        "Bank export with 3 account metadata preamble rows and blank line before header on row 5",
        (
            "Account Holder: SYNTHETIC USER\n"
            "Account Number: XXXXXXXXXXXX\n"
            "Statement Period: 01/04/2024 to 30/04/2024\n"
            "\n"
            "Date,Description,Amount,Account\n"
            "01/04/2024,NEFT CR:HDFC0001234 SALARY CREDIT APRIL,85000.00,Savings\n"
            "02/04/2024,UPI/P2M/123456789012/swiggy@ybl/Order,-450.00,Savings\n"
            "03/04/2024,POS DEBIT VISA DDA 0423 AMZN MKTP US,-1200.00,Savings\n"
            "04/04/2024,NACH DR HDFC0001234 LIC OF INDIA PREMIUM,-1500.00,Savings\n"
            "05/04/2024,UPI/P2M/987654321098/bigbasket@paytm/Groceries,-2300.00,Savings\n"
        ),
    ),
    "with_bom": (
        "UTF-8 BOM (\\ufeff) prefixed CSV matching simple_valid content",
        (
            "\ufeffDate,Description,Amount,Account\n"
            "01/04/2024,NEFT CR:HDFC0001234 SALARY CREDIT APRIL,85000.00,Savings\n"
            "02/04/2024,UPI/P2M/123456789012/swiggy@ybl/Order,-450.00,Savings\n"
            "03/04/2024,POS DEBIT VISA DDA 0423 AMZN MKTP US,-1200.00,Savings\n"
            "04/04/2024,NACH DR HDFC0001234 LIC OF INDIA PREMIUM,-1500.00,Savings\n"
            "05/04/2024,UPI/P2M/987654321098/bigbasket@paytm/Groceries,-2300.00,Savings\n"
        ),
    ),
    "indian_grouping": (
        "Indian lakh/crore comma-grouped currency amounts in quoted CSV cells",
        (
            "Date,Description,Amount,Account\n"
            '01/04/2024,NEFT CR:HDFC0001234 ANNUAL BONUS,"2,50,000.00",Savings\n'
            '05/04/2024,NEFT DR:HDFC0001234 PROPERTY BOOKING,"-1,23,456.78",Savings\n'
            '10/04/2024,UPI/P2M/321098765432/amazon@okaxis/Appliances,"-1,05,000.00",Savings\n'
            '15/04/2024,NEFT DR:HDFC0001234 LANDLORD RENT,"-25,000.00",Savings\n'
        ),
    ),
    "accounting_negatives": (
        "Parenthesized accounting negative notation (1,234.56) for outflows",
        (
            "Date,Description,Amount,Account\n"
            '01/04/2024,NEFT CR:HDFC0001234 SALARY CREDIT,"85,000.00",Savings\n'
            '02/04/2024,UPI/P2M/111222333444/swiggy@ybl/Order,"(1,234.56)",Savings\n'
            '04/04/2024,POS DEBIT VISA 1122 BIGBASKET,"(2,500.00)",Savings\n'
            '06/04/2024,NACH DR HDFC0001234 BESCOM ELECTRICITY,"(980.50)",Savings\n'
        ),
    ),
    "mixed_date_formats": (
        "Mixed DD/MM/YYYY and YYYY-MM-DD date formats within one CSV statement",
        (
            "Date,Description,Amount,Account\n"
            "01/04/2024,SWIGGY ORDER,-450.00,Savings\n"
            "2024-04-02,ZOMATO ORDER,-550.00,Savings\n"
            "03/04/2024,UBER RIDE,-200.00,Savings\n"
            "2024-04-04,OLA RIDE,-150.00,Savings\n"
        ),
    ),
    "upi_narrations": (
        "Eight UPI narration variants across P2M, P2P, DR, and AUTOPAY patterns",
        (
            "Date,Description,Amount,Account\n"
            "01/04/2024,UPI/P2M/123456789012/swiggy@okaxis/Order,-320.00,Savings\n"
            "02/04/2024,UPI-P2P-987654321098-rahul@ybl-Split bill,-600.00,Savings\n"
            "03/04/2024,UPI/DR/123456789013/amazon@apl/Shopping,-1499.00,Savings\n"
            "04/04/2024,UPI/AUTOPAY/NETFLIX/123456789014/netflix@icici,-649.00,Savings\n"
            "05/04/2024,UPI/P2M/123456789015/zomato@ybl/Dinner,-540.00,Savings\n"
            "06/04/2024,UPI/P2M/123456789016/uber@paytm/Cab Ride,-240.00,Savings\n"
            "07/04/2024,UPI/CR/123456789017/friend@okicici/Reimbursement,500.00,Savings\n"
            "08/04/2024,UPI/AUTOPAY/SPOTIFY/123456789018/spotify@ibl,-119.00,Savings\n"
        ),
    ),
    "nach_mandates": (
        "Four NACH DR mandate rows carrying 20-character synthetic UMRNs",
        (
            "Date,Description,Amount,Account\n"
            "05/04/2024,NACH DR HDFC0000123456789012 LIC OF INDIA PREMIUM,-1500.00,Savings\n"
            "07/04/2024,NACH DR ICIC0000123456789012 HDFC MUTUAL FUND SIP,-5000.00,Savings\n"
            "12/04/2024,NACH DR SBIN0000123456789012 AIRTEL POSTPAID,-599.00,Savings\n"
            "18/04/2024,NACH DR AXIS0000123456789012 BESCOM ELECTRICITY,-1420.00,Savings\n"
        ),
    ),
    "refunds": (
        "Two merchant purchases paired with matching positive refunds within 5 days",
        (
            "Date,Description,Amount,Account\n"
            "01/04/2024,UPI/P2M/123456789012/amazon@apl/Electronics,-5000.00,Savings\n"
            "03/04/2024,POS DEBIT VISA 4411 FLIPKART,-2200.00,Savings\n"
            "05/04/2024,REFUND AMAZON 884411,5000.00,Savings\n"
            "07/04/2024,REFUND FLIPKART 993322,2200.00,Savings\n"
        ),
    ),
    "internal_transfers": (
        "Paired internal self-transfer outflow from Savings and inflow to Wallet",
        (
            "Date,Description,Amount,Account\n"
            "10/04/2024,NEFT DR:SELF TRANSFER TO WALLET,-5000.00,Savings\n"
            "10/04/2024,NEFT CR:SELF TRANSFER FROM SAVINGS,5000.00,Wallet\n"
        ),
    ),
    "credit_card_payment": (
        "Credit card bill payment from Savings alongside card purchases in Credit Card account",
        (
            "Date,Description,Amount,Account\n"
            "02/04/2024,POS DEBIT VISA 1122 SWIGGY,-1200.00,Credit Card\n"
            "05/04/2024,POS DEBIT VISA 1122 AMAZON,-8800.00,Credit Card\n"
            "15/04/2024,NEFT DR:CC PAYMENT HDFC,-10000.00,Savings\n"
        ),
    ),
    "malformed_rows": (
        "Mixed valid and malformed rows (invalid date, invalid amount, empty description)",
        (
            "Date,Description,Amount,Account\n"
            "01/04/2024,SWIGGY ORDER,-450.00,Savings\n"
            "INVALID_DATE,ZOMATO ORDER,-550.00,Savings\n"
            "03/04/2024,UBER RIDE,BAD_AMOUNT,Savings\n"
            "04/04/2024,,-100.00,Savings\n"
            "05/04/2024,VALID ROW,-200.00,Savings\n"
        ),
    ),
    "header_only": (
        "Header row with zero transaction data rows",
        "Date,Description,Amount,Account\n",
    ),
    "empty": (
        "Zero-byte empty CSV file",
        "",
    ),
    "single_column": (
        "Single-column CSV rejected as unusable schema by HeaderDetector",
        "Date\n01/04/2024\n02/04/2024\n03/04/2024\n",
    ),
}


def _enrich_transaction(
    txn: Transaction,
    rule_engine: CategoryRuleEngine,
    dictionary_lookup: DictionaryLookup,
    resolver: MerchantResolver,
) -> tuple[TransactionCategory, str | None]:
    """Run deterministic cleaning, entity resolution, and Tier 1/2 categorization."""
    narration = clean_narration(txn.description)
    res = resolver.resolve(
        narration.counterparty or narration.cleaned,
        vpa=narration.vpa,
        channel=narration.channel,
    )
    merchant = (
        res.merchant.value
        if res.is_resolved and res.merchant is not None
        else (narration.counterparty or txn.merchant)
    )

    category = txn.category
    t1 = rule_engine.categorize(narration.cleaned, channel=narration.channel, amount=txn.amount)
    if t1.is_confident:
        category = t1.category
    else:
        t2 = dictionary_lookup.lookup(raw=narration.cleaned, vpa=narration.vpa)
        if t2.is_resolved and not t2.is_aggregator and t2.category is not None:
            category = t2.category
        elif narration.category_hint is not None:
            category = narration.category_hint
        elif t1.category != TransactionCategory.OTHER:
            category = t1.category

    if txn.amount > Decimal("0") and category == TransactionCategory.OTHER:
        category = TransactionCategory.INCOME

    return category, merchant


def _build_expected_payload(
    *,
    fixture_name: str,
    description: str,
    parse_result: ParseResult,
    rule_engine: CategoryRuleEngine,
    dictionary_lookup: DictionaryLookup,
    resolver: MerchantResolver,
    notes: str | None = None,
) -> dict[str, Any]:
    """Serialize a ParseResult + deterministic post-cleaning expectations to JSON."""
    serialized_txns: list[dict[str, Any]] = []
    for txn in parse_result.transactions:
        category, merchant = _enrich_transaction(txn, rule_engine, dictionary_lookup, resolver)
        serialized_txns.append(
            {
                "date": txn.date.isoformat(),
                "amount": f"{txn.amount:.2f}",
                "category": category.value,
                "merchant": merchant,
                "account": txn.account,
            }
        )

    expected_block: dict[str, Any] = {
        "transaction_count": len(parse_result.transactions),
        "error_count": len(parse_result.errors),
        "transactions": serialized_txns,
    }
    if parse_result.errors:
        expected_block["errors"] = [
            {"row_number": err.row_number, "message": err.message} for err in parse_result.errors
        ]

    payload: dict[str, Any] = {
        "fixture": fixture_name,
        "description": description,
        "expected": expected_block,
    }
    if notes is not None:
        payload["notes"] = notes
    return payload


def _build_xlsx_fixtures() -> None:
    """Generate simple_valid.xlsx and with_preamble.xlsx with proper Excel date cells."""
    import openpyxl

    _XLSX_DIR.mkdir(parents=True, exist_ok=True)
    rows = [
        (date(2024, 4, 1), "NEFT CR:HDFC0001234 SALARY CREDIT APRIL", 85000.00, "Savings"),
        (date(2024, 4, 2), "UPI/P2M/123456789012/swiggy@ybl/Order", -450.00, "Savings"),
        (date(2024, 4, 3), "POS DEBIT VISA DDA 0423 AMZN MKTP US", -1200.00, "Savings"),
        (date(2024, 4, 4), "NACH DR HDFC0001234 LIC OF INDIA PREMIUM", -1500.00, "Savings"),
        (date(2024, 4, 5), "UPI/P2M/987654321098/bigbasket@paytm/Groceries", -2300.00, "Savings"),
    ]

    for stem, with_preamble in (("simple_valid", False), ("with_preamble", True)):
        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "Statement"

        if with_preamble:
            ws.append(["Account Holder: SYNTHETIC USER"])
            ws.append(["Account Number: XXXXXXXXXXXX"])
            ws.append(["Statement Period: 01/04/2024 to 30/04/2024"])

        ws.append(["Date", "Description", "Amount", "Account"])
        for dt_val, desc, amt, acct in rows:
            ws.append([datetime(dt_val.year, dt_val.month, dt_val.day), desc, amt, acct])
            date_cell = ws.cell(row=ws.max_row, column=1)
            date_cell.number_format = "DD/MM/YYYY"

        wb.save(_XLSX_DIR / f"{stem}.xlsx")


def _build_pdf_fixtures() -> None:
    """Generate text-layer simple_valid.pdf and scanned image-only no_text_layer.pdf."""
    from fpdf import FPDF
    from PIL import Image, ImageDraw

    _PDF_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Text-layer PDF with fixed column coordinates for PDFParser
    pdf = FPDF(unit="pt", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()
    pdf.set_font("Helvetica", style="B", size=10)

    col_x = (40, 125, 390, 480)
    headers = ("Date", "Description", "Amount", "Account")
    y = 60
    for x, label in zip(col_x, headers, strict=True):
        pdf.set_xy(x, y)
        pdf.cell(w=0, h=14, text=label)

    pdf.set_font("Helvetica", size=9)
    table_rows = [
        ("01/04/2024", "NEFT CR:HDFC0001234 SALARY CREDIT APRIL", "85000.00", "Savings"),
        ("02/04/2024", "UPI/P2M/123456789012/swiggy@ybl/Order", "-450.00", "Savings"),
        ("03/04/2024", "POS DEBIT VISA DDA 0423 AMZN MKTP US", "-1200.00", "Savings"),
        ("04/04/2024", "NACH DR HDFC0001234 LIC OF INDIA PREMIUM", "-1500.00", "Savings"),
        ("05/04/2024", "UPI/P2M/987654321098/bigbasket@paytm/Groceries", "-2300.00", "Savings"),
    ]
    for idx, row in enumerate(table_rows, start=1):
        row_y = y + idx * 20
        for x, val in zip(col_x, row, strict=True):
            pdf.set_xy(x, row_y)
            pdf.cell(w=0, h=14, text=val)

    pdf.output(str(_PDF_DIR / "simple_valid.pdf"))

    # 2. Image-only PDF (no extractable text layer)
    img = Image.new("RGB", (600, 200), color="white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((20, 20, 580, 180), outline="black", width=2)
    draw.text((40, 80), "Scanned image-only statement placeholder", fill="black")

    img_bytes = io.BytesIO()
    img.save(img_bytes, format="PNG")
    img_bytes.seek(0)

    scanned = FPDF(unit="pt", format="A4")
    scanned.add_page()
    scanned.image(img_bytes, x=40, y=60, w=500)
    scanned.output(str(_PDF_DIR / "no_text_layer.pdf"))


def build_all() -> None:
    """Regenerate all fixtures and validate every expected JSON against current parsers."""
    _CSV_DIR.mkdir(parents=True, exist_ok=True)
    _EXPECTED_DIR.mkdir(parents=True, exist_ok=True)

    rule_engine = CategoryRuleEngine(_CATEGORIES_YAML)
    dictionary_lookup = DictionaryLookup()
    resolver = MerchantResolver()
    csv_parser = CSVParser()
    xlsx_parser = XLSXParser()
    pdf_parser = PDFParser()

    for stem, (desc, content) in CSV_FIXTURES.items():
        csv_path = _CSV_DIR / f"{stem}.csv"
        csv_path.write_bytes(content.encode("utf-8"))
        parsed = csv_parser.parse(csv_path)

        notes = None
        if stem == "mixed_date_formats":
            notes = (
                "CSVParser parses each row individually against DEFAULT_DATE_FORMATS; "
                "DateParser (Task 2.2) flags mixed DD/MM/YYYY and YYYY-MM-DD columns as "
                "ambiguity_resolved_by='mixed'."
            )

        expected = _build_expected_payload(
            fixture_name=f"{stem}.csv",
            description=desc,
            parse_result=parsed,
            rule_engine=rule_engine,
            dictionary_lookup=dictionary_lookup,
            resolver=resolver,
            notes=notes,
        )
        (_EXPECTED_DIR / f"{stem}.json").write_text(
            json.dumps(expected, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    _build_xlsx_fixtures()
    for stem in ("simple_valid", "with_preamble"):
        xlsx_path = _XLSX_DIR / f"{stem}.xlsx"
        xlsx_parsed = xlsx_parser.parse(xlsx_path)
        csv_expected = json.loads((_EXPECTED_DIR / f"{stem}.json").read_text(encoding="utf-8"))
        assert len(xlsx_parsed.transactions) == csv_expected["expected"]["transaction_count"], (
            f"XLSX {stem} count mismatch"
        )
        assert len(xlsx_parsed.errors) == csv_expected["expected"]["error_count"]

    _build_pdf_fixtures()
    simple_pdf_parsed = pdf_parser.parse(_PDF_DIR / "simple_valid.pdf")
    assert len(simple_pdf_parsed.transactions) >= 3, (
        f"Expected >=3 PDF transactions, got {len(simple_pdf_parsed.transactions)}"
    )

    no_text_parsed = pdf_parser.parse(_PDF_DIR / "no_text_layer.pdf")
    no_text_expected = _build_expected_payload(
        fixture_name="no_text_layer.pdf",
        description="Image-only PDF containing zero extractable text words",
        parse_result=no_text_parsed,
        rule_engine=rule_engine,
        dictionary_lookup=dictionary_lookup,
        resolver=resolver,
    )
    (_EXPECTED_DIR / "no_text_layer.json").write_text(
        json.dumps(no_text_expected, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print(
        f"Built {len(CSV_FIXTURES)} CSV, 2 XLSX, 2 PDF fixtures and "
        f"{len(list(_EXPECTED_DIR.glob('*.json')))} expected JSON files."
    )


if __name__ == "__main__":
    build_all()
