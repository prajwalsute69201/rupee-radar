# Curated Golden Test Fixtures

Hand-verified, minimal synthetic statement fixtures exercising edge cases in parsing, narration cleaning, entity resolution, categorization, transfer filtering, and refund offsetting. Each file contains only synthetic data (zero real PII or personal VPAs).

## Fixtures Index

| Fixture | Format | Purpose | Expected Txns | Expected Errors |
|---|---|---|---|---|
| `csv/simple_valid.csv` | CSV | Baseline valid 5-row statement | 5 | 0 |
| `csv/with_preamble.csv` | CSV | 3 metadata rows + blank line before header on row 5 | 5 | 0 |
| `csv/with_bom.csv` | CSV | UTF-8 BOM (`\ufeff`) prefixed CSV | 5 | 0 |
| `csv/indian_grouping.csv` | CSV | Indian lakh/crore comma grouping (`2,50,000.00`) | 4 | 0 |
| `csv/accounting_negatives.csv` | CSV | Parenthesized accounting negatives `(1,234.56)` | 4 | 0 |
| `csv/mixed_date_formats.csv` | CSV | Mixed `DD/MM/YYYY` and `YYYY-MM-DD` date formats | 4 | 0 |
| `csv/upi_narrations.csv` | CSV | Eight UPI P2M/P2P/DR/AUTOPAY narration patterns | 8 | 0 |
| `csv/nach_mandates.csv` | CSV | NACH mandate debits with 20-char synthetic UMRNs | 4 | 0 |
| `csv/refunds.csv` | CSV | Two purchases paired with matching positive refunds | 4 | 0 |
| `csv/internal_transfers.csv` | CSV | Paired Savings-to-Wallet self-transfer outflow/inflow | 2 | 0 |
| `csv/credit_card_payment.csv` | CSV | Credit card bill payment paired with card spend rows | 3 | 0 |
| `csv/malformed_rows.csv` | CSV | Valid rows mixed with invalid date, amount, and empty description | 2 | 3 |
| `csv/header_only.csv` | CSV | Valid header row with zero data rows | 0 | 0 |
| `csv/empty.csv` | CSV | Zero-byte empty file | 0 | 0 |
| `csv/single_column.csv` | CSV | Single-column file rejected as unusable schema | 0 | 1 |
| `xlsx/simple_valid.xlsx` | XLSX | Baseline 5-row Excel workbook with date-formatted cells | 5 | 0 |
| `xlsx/with_preamble.xlsx` | XLSX | Excel workbook with 3 metadata preamble rows before header | 5 | 0 |
| `pdf/simple_valid.pdf` | PDF | Text-layer PDF statement table (5 transactions) | 5 | 0 |
| `pdf/no_text_layer.pdf` | PDF | Image-only PDF without extractable text layer | 0 | 1 |

## Expected Files

Companion ground-truth expectations live in `expected/<stem>.json`. For shared stems (`simple_valid` and `with_preamble`), the XLSX and PDF fixtures mirror the transaction counts and schemas documented in `expected/simple_valid.json` and `expected/with_preamble.json`.

## Regenerating Fixtures

```bash
.venv/Scripts/python.exe data/synthetic_samples/_build_fixtures.py
```

Running `_build_fixtures.py` deterministically regenerates all CSV, XLSX, PDF, and `expected/*.json` files and validates them against `CSVParser`, `XLSXParser`, `PDFParser`, and the deterministic cleaning/categorization pipeline.
