"""Maintainer script to validate ``data/synthetic_samples/ground_truth_labels.json``.

Checks:
1. Loads the JSON and validates required top-level metadata fields.
2. Verifies every declared fixture file exists and every sample file under
   ``csv/``, ``xlsx/``, and ``pdf/`` is covered.
3. Parses each fixture via ``CSVParser`` / ``XLSXParser`` / ``PDFParser`` and checks that
   ``transaction_index`` values are valid, ordered post-parse indices and that
   ``raw_description`` matches ``ParseResult.transactions[idx].description``.
4. Validates enum fields against ``TransactionCategory``, ``CanonicalMerchant``,
   ``Frequency``, ``TransferType``, and ``RefundType``.
5. Recomputes the ``aggregates`` block and asserts exact equality with the declared summary.

Note:
    Required sanity check before committing any change to ``ground_truth_labels.json`` or
    the curated fixtures under ``data/synthetic_samples/``.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.analytics.refund_offsetter import RefundType  # noqa: E402
from src.analytics.transfer_filter import TransferType  # noqa: E402
from src.entity_resolution.aliases import CanonicalMerchant  # noqa: E402
from src.models.recurring import Frequency  # noqa: E402
from src.models.transaction import TransactionCategory  # noqa: E402
from src.parsers.base import ParseResult  # noqa: E402
from src.parsers.csv_parser import CSVParser  # noqa: E402
from src.parsers.pdf_parser import PDFParser  # noqa: E402
from src.parsers.xlsx_parser import XLSXParser  # noqa: E402

_BASE_DIR = Path(__file__).resolve().parent
_LABELS_PATH = _BASE_DIR / "ground_truth_labels.json"
_VALID_CONFIDENCE = frozenset({"high", "medium", "low"})
_VALID_CATEGORIES = frozenset(c.value for c in TransactionCategory)
_VALID_CANONICAL_MERCHANTS = frozenset(m.name for m in CanonicalMerchant)
_VALID_FREQUENCIES = frozenset(f.value for f in Frequency)
_VALID_TRANSFER_TYPES = frozenset(t.value for t in TransferType)
_VALID_REFUND_TYPES = frozenset(r.value for r in RefundType)
_REQUIRED_LABEL_KEYS = frozenset(
    {
        "transaction_index",
        "raw_description",
        "expected_category",
        "expected_merchant",
        "expected_canonical_merchant",
        "expected_is_recurring",
        "expected_frequency",
        "expected_transfer_type",
        "expected_refund_type",
        "label_confidence",
        "notes",
    }
)


def _parse_fixture(
    fixture_path: Path,
    csv_parser: CSVParser,
    xlsx_parser: XLSXParser,
    pdf_parser: PDFParser,
) -> ParseResult:
    """Parse a fixture file using the parser matching its extension."""
    suffix = fixture_path.suffix.lower()
    if suffix == ".csv":
        return csv_parser.parse(fixture_path)
    if suffix == ".xlsx":
        return xlsx_parser.parse(fixture_path)
    if suffix == ".pdf":
        return pdf_parser.parse(fixture_path)
    raise ValueError(f"Unsupported fixture extension: {fixture_path}")


def _discover_sample_fixtures() -> set[str]:
    """Return relative POSIX paths of all fixture files under csv/, xlsx/, and pdf/."""
    discovered: set[str] = set()
    for folder, pattern in (("csv", "*.csv"), ("xlsx", "*.xlsx"), ("pdf", "*.pdf")):
        for path in (_BASE_DIR / folder).glob(pattern):
            discovered.add(f"{folder}/{path.name}")
    return discovered


def _validate_entry(
    fixture_rel: str,
    entry: dict[str, Any],
    parsed_count: int,
    parsed_descriptions: list[str],
    errors: list[str],
) -> None:
    """Validate schema, bounds, and enum values for a single transaction label."""
    missing_keys = _REQUIRED_LABEL_KEYS - set(entry.keys())
    if missing_keys:
        errors.append(f"{fixture_rel}: label missing keys {sorted(missing_keys)}")
        return

    idx = entry["transaction_index"]
    if not isinstance(idx, int) or isinstance(idx, bool):
        errors.append(f"{fixture_rel}: invalid transaction_index {idx!r}")
        return
    if idx < 0 or idx >= parsed_count:
        errors.append(
            f"{fixture_rel}: transaction_index {idx} out of bounds (parsed count={parsed_count})"
        )
        return

    raw_desc = entry["raw_description"]
    if raw_desc != parsed_descriptions[idx]:
        errors.append(
            f"{fixture_rel}[{idx}]: raw_description {raw_desc!r} != parsed {parsed_descriptions[idx]!r}"
        )

    cat = entry["expected_category"]
    if cat not in _VALID_CATEGORIES:
        errors.append(f"{fixture_rel}[{idx}]: invalid expected_category {cat!r}")

    merchant = entry["expected_merchant"]
    if merchant is not None and (not isinstance(merchant, str) or merchant == ""):
        errors.append(f"{fixture_rel}[{idx}]: expected_merchant must be non-empty str or null")

    canon = entry["expected_canonical_merchant"]
    if canon is not None and canon not in _VALID_CANONICAL_MERCHANTS:
        errors.append(f"{fixture_rel}[{idx}]: invalid expected_canonical_merchant {canon!r}")

    is_rec = entry["expected_is_recurring"]
    freq = entry["expected_frequency"]
    if not isinstance(is_rec, bool):
        errors.append(f"{fixture_rel}[{idx}]: expected_is_recurring must be bool")
    elif is_rec and freq not in _VALID_FREQUENCIES:
        errors.append(
            f"{fixture_rel}[{idx}]: recurring label requires valid frequency, got {freq!r}"
        )
    elif not is_rec and freq is not None:
        errors.append(f"{fixture_rel}[{idx}]: non-recurring label must have null frequency")

    ttype = entry["expected_transfer_type"]
    if ttype not in _VALID_TRANSFER_TYPES:
        errors.append(f"{fixture_rel}[{idx}]: invalid expected_transfer_type {ttype!r}")

    rtype = entry["expected_refund_type"]
    if rtype not in _VALID_REFUND_TYPES:
        errors.append(f"{fixture_rel}[{idx}]: invalid expected_refund_type {rtype!r}")

    conf = entry["label_confidence"]
    if conf not in _VALID_CONFIDENCE:
        errors.append(f"{fixture_rel}[{idx}]: invalid label_confidence {conf!r}")

    notes = entry["notes"]
    if not isinstance(notes, str) or not notes.strip():
        errors.append(f"{fixture_rel}[{idx}]: notes must be a non-empty string")


def validate_labels(labels_path: Path = _LABELS_PATH) -> list[str]:
    """Validate ground_truth_labels.json and return a list of validation errors."""
    data = json.loads(labels_path.read_text(encoding="utf-8"))
    errors: list[str] = []

    for req_key in ("version", "created_at", "description", "fixtures", "aggregates"):
        if req_key not in data:
            errors.append(f"Missing top-level key: {req_key}")

    fixtures = data.get("fixtures", {})
    if not isinstance(fixtures, dict):
        return [*errors, "'fixtures' must be a JSON object"]

    discovered = _discover_sample_fixtures()
    declared = set(fixtures.keys())
    for missing_fixture in sorted(discovered - declared):
        errors.append(f"Fixture on disk missing from ground_truth_labels.json: {missing_fixture}")

    csv_parser = CSVParser()
    xlsx_parser = XLSXParser()
    pdf_parser = PDFParser()

    cat_counts: Counter[str] = Counter()
    conf_counts: Counter[str] = Counter()
    total_labeled = 0
    recurring_count = 0
    transfer_count = 0
    refund_count = 0

    for fixture_rel, fixture_data in fixtures.items():
        fixture_path = _BASE_DIR / fixture_rel
        if not fixture_path.is_file():
            errors.append(f"Declared fixture does not exist on disk: {fixture_rel}")
            continue

        parsed = _parse_fixture(fixture_path, csv_parser, xlsx_parser, pdf_parser)
        parsed_descriptions = [t.description for t in parsed.transactions]
        labeled_txns = fixture_data.get("transactions")
        if not isinstance(labeled_txns, list):
            errors.append(f"{fixture_rel}: 'transactions' must be a list")
            continue

        expected_indices = list(range(len(parsed.transactions)))
        actual_indices = [
            entry.get("transaction_index") for entry in labeled_txns if isinstance(entry, dict)
        ]
        if actual_indices != expected_indices:
            errors.append(
                f"{fixture_rel}: transaction_index list {actual_indices} != expected {expected_indices}"
            )

        for entry in labeled_txns:
            if not isinstance(entry, dict):
                errors.append(f"{fixture_rel}: transaction label entry must be an object")
                continue
            _validate_entry(
                fixture_rel,
                entry,
                len(parsed.transactions),
                parsed_descriptions,
                errors,
            )
            total_labeled += 1
            cat_counts[str(entry.get("expected_category"))] += 1
            conf_counts[str(entry.get("label_confidence"))] += 1
            if entry.get("expected_is_recurring") is True:
                recurring_count += 1
            if entry.get("expected_transfer_type") != TransferType.NOT_TRANSFER.value:
                transfer_count += 1
            if entry.get("expected_refund_type") != RefundType.NOT_REFUND.value:
                refund_count += 1

    computed_aggregates = {
        "total_labeled_transactions": total_labeled,
        "by_category": dict(sorted(cat_counts.items())),
        "by_confidence": dict(sorted(conf_counts.items())),
        "recurring_transactions": recurring_count,
        "transfer_transactions": transfer_count,
        "refund_transactions": refund_count,
    }
    declared_aggregates = data.get("aggregates")
    if declared_aggregates != computed_aggregates:
        errors.append(
            f"Aggregates mismatch: declared={declared_aggregates!r} != computed={computed_aggregates!r}"
        )

    return errors


def main() -> int:
    """CLI entrypoint for validating ground truth benchmark labels."""
    errors = validate_labels()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    data = json.loads(_LABELS_PATH.read_text(encoding="utf-8"))
    agg = data["aggregates"]
    print(
        f"Validated {len(data['fixtures'])} fixtures and "
        f"{agg['total_labeled_transactions']} labeled transactions "
        f"(high={agg['by_confidence'].get('high', 0)}, "
        f"medium={agg['by_confidence'].get('medium', 0)}, "
        f"low={agg['by_confidence'].get('low', 0)})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
