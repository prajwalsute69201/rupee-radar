# RupeeRadar: Engineering & Coding Conventions

> **Document Version:** 1.0.0  
> **Status:** Active Standard  
> **Related Documents:**  
> - [Problem_Statement.md](file:///d:/rupee-radar/Problem_Statement.md)  
> - [Architecture.md](file:///d:/rupee-radar/Architecture.md)  
> - [implementationPlan.md](file:///d:/rupee-radar/implementationPlan.md)  

---

## Table of Contents

1. [Purpose & Scope](#1-purpose--scope)
2. [Language, Tooling & Environment Standards](#2-language-tooling--environment-standards)
3. [Repository & Code Structure Conventions](#3-repository--code-structure-conventions)
4. [Naming Conventions & Code Style](#4-naming-conventions--code-style)
5. [Financial Domain & Data Representation Rules](#5-financial-domain--data-representation-rules)
6. [Categorization & Taxonomy Invariants](#6-categorization--taxonomy-invariants)
7. [The Zero-Hallucination Axiom & AI Contracts](#7-the-zero-hallucination-axiom--ai-contracts)
8. [Privacy, Security & PII Protection Guidelines](#8-privacy-security--pii-protection-guidelines)
9. [Error Handling, Resilience & Logging Rules](#9-error-handling-resilience--logging-rules)
10. [Testing & Quality Assurance Standards](#10-testing--quality-assurance-standards)
11. [Documentation & Git Commit Conventions](#11-documentation--git-commit-conventions)

---

## 1. Purpose & Scope

This document establishes the official engineering standards, programming conventions, architectural guardrails, and data integrity rules for the **RupeeRadar** codebase. 

Adherence to these conventions is **mandatory** for all contributors and automated code generation agents. These rules ensure that RupeeRadar remains:
- **Auditable & Deterministic:** Financial numbers are consistently accurate down to the paise.
- **Privacy-Compliant:** Sensitive user financial data and PII are never leaked or persisted unsafely.
- **Maintainable & Modular:** Clear component boundaries ensure high testability and seamless extensibility.

---

## 2. Language, Tooling & Environment Standards

### 2.1 Python Runtime & Packaging
- **Python Version:** Strictly Python **3.11** or higher (leveraging improved exception groups, `typing.Self`, and performance optimizations).
- **Package Manager:** `pip` with `pyproject.toml` and pinned `requirements.txt`.
- **Virtual Environment:** Dedicated `.venv` created via `python -m venv .venv`.

### 2.2 Static Analysis & Formatting
- **Linter & Formatter:** **Ruff** (`ruff check .` and `ruff format .`).
  - Target line length: **100 characters** (balances readability for data pipelines without excessive line wrapping).
  - Indentation: **4 spaces** (no tabs).
  - Quotes: Double quotes (`"`) for strings and docstrings; single quotes (`'`) permitted for raw dictionary keys or simple regexes where readability improves.
- **Type Checking:** **Mypy** with strict settings enabled:
  ```ini
  [mypy]
  python_version = 3.11
  strict = true
  disallow_untyped_defs = true
  disallow_incomplete_defs = true
  check_untyped_defs = true
  no_implicit_optional = true
  warn_redundant_casts = true
  warn_unused_ignores = true
  warn_return_any = true
  ```
- **Type Annotations:** All function signatures, class attributes, and public module exports must be fully typed. Use modern built-in generics (`list[str]`, `dict[str, float]`, `tuple[int, ...]`) instead of `typing.List` or `typing.Dict`.

---

## 3. Repository & Code Structure Conventions

### 3.1 Modular Separation of Concerns
Each directory in `src/` represents a single, well-isolated domain responsibility:

| Package | Responsibility | Invariant / Boundary Rule |
|:---|:---|:---|
| `src/models/` | Data schemas & canonical contracts | Pure Pydantic v2 classes; zero business logic or I/O. |
| `src/parsers/` | File ingestion & format decoding | Ingests raw streams/bytes; outputs raw tabular rows. No categorization or entity resolution. |
| `src/cleaners/` | Scalar & text normalization | Strips noise, parses dates & numbers. Never calls external LLMs. |
| `src/entity_resolution/` | Brand & merchant extraction | Resolves canonical brand names from narrations using deterministic regex & dictionary lookup. |
| `src/categorizers/` | Multi-tier category classification | Assigns 1 of 10 categories; returns confidence score & tier source. |
| `src/analytics/` | Recurring detection & financial math | Strictly deterministic arithmetic. Zero AI involvement. |
| `src/insights/` | Grounded narrative synthesis | Consumes quantitative Fact Sheets; enforces post-synthesis numeric guardrails. |
| `src/security/` | PII scrubbing & memory hygiene | Strips PAN, phone, VPA, and account numbers prior to external logging or LLM transmission. |
| `src/ui/` | Presentation & dashboard | Renders Streamlit components; consumes pipeline services; manages reactive user state. |

### 3.2 Prohibited Anti-Patterns
1. **No Circular Imports:** Modules must follow a strict unidirectional dependency graph:  
   `models` $\to$ `parsers` $\to$ `cleaners` $\to$ `entity_resolution` $\to$ `categorizers` $\to$ `analytics` $\to$ `insights` $\to$ `ui`.
2. **No Inline I/O in Business Logic:** Pure transformation functions (cleaning, metrics, categorizing) must accept in-memory data structures (`DataFrame`, `list[NormalizedTransaction]`) and never trigger disk reads or file downloads directly.
3. **No Direct Execution on Import:** Modules must not execute code on import. Use `if __name__ == "__main__":` strictly for CLI entrypoints or debug scripts.

---

## 4. Naming Conventions & Code Style

### 4.1 Identifiers

| Artifact | Convention | Examples | Notes |
|:---|:---|:---|:---|
| **Python Files** | `snake_case.py` | `currency_parser.py`, `recurring_detector.py` | Descriptive nouns or verb-nouns; no abbreviations. |
| **Classes** | `PascalCase` | `NormalizedTransaction`, `BaseStatementParser` | Nouns; abstract bases prefixed with `Base`. |
| **Interfaces / Protocols**| `PascalCase` | `StatementParserProtocol`, `CategorizerInterface` | Suffix with `Protocol` or `Interface`. |
| **Pydantic Models** | `PascalCase` | `TransactionSchema`, `FinancialMetricsSummary` | Entity names or suffix with `Schema` / `Summary`. |
| **Functions / Methods** | `snake_case()` | `parse_indian_currency()`, `detect_cadence()` | Imperative verbs describing the action. |
| **Variables** | `snake_case` | `clean_narration`, `total_income` | Meaningful names; avoid single-letter variables except loop counters `i, j`. |
| **Constants** | `UPPER_SNAKE_CASE`| `DEFAULT_CONFIDENCE_THRESHOLD`, `MAX_STATEMENT_ROWS` | Declared at module top or in `config/settings.py`. |
| **Enums** | `PascalCase` (Class)<br>`UPPER_SNAKE_CASE` (Members) | `CategoryEnum.FOOD`, `TransactionType.DEBIT` | Enums inherit from `(str, Enum)` for serialization. |
| **Custom Exceptions** | `PascalCase` | `StatementParseError`, `PIIRedactionError` | Suffix with `Error` or `Exception`. |

### 4.2 Docstring Conventions (Google Style)
Every public module, class, and function must include Google-style docstrings with types inferred by annotations:

```python
def parse_indian_currency(raw_value: str | float | int) -> tuple[float, str | None]:
    """Parses Indian currency strings into a standardized float and detected sign.

    Handles Indian grouping formats (e.g., '1,25,000.50'), currency symbols ('₹', 'Rs.'),
    and trailing debit/credit signifiers ('Dr', 'Cr').

    Args:
        raw_value: The unparsed scalar value from the statement row.

    Returns:
        A tuple of (absolute_amount, direction_indicator), where direction_indicator
        is 'debit', 'credit', or None if not indicated in the string.

    Raises:
        CurrencyParseError: If the input string cannot be parsed into a numeric value.
    """
```

---

## 5. Financial Domain & Data Representation Rules

Financial data requires rigorous type safety and formatting discipline.

### 5.1 Currency & Monetary Values
1. **Internal Storage:**
   - Amounts must be stored as **`float` (or `Decimal` for banking reconciliation)** rounded to **2 decimal places** (`round(val, 2)`).
   - Invariant: `amount >= 0.00`. An amount is **always non-negative**.
   - Transaction directionality is represented solely by the `type` field (`"debit"` or `"credit"`). Never represent a debit as a negative amount in the canonical schema.
2. **Presentation Formatting:**
   - Currency symbols (`₹`) and commas must **never** be stored in internal data models or database tables.
   - For UI rendering, use the designated formatting utility:
     ```python
     def format_inr(amount: float, include_symbol: bool = True) -> str:
         # Formats 1250000.50 -> '₹12,50,000.50' (Indian numbering format)
     ```

### 5.2 Date & Time Standards
1. **ISO 8601 Exclusively:** All dates in models must be typed as `datetime.date` and serialized as ISO-8601 strings: `YYYY-MM-DD` (e.g., `2026-10-14`).
2. **Indian Statement Date Disambiguation:**
   - Bank statements in India frequently alternate between `DD/MM/YYYY`, `DD-MM-YYYY`, and `DD-Mon-YYYY`.
   - Never assume `MM/DD/YYYY`. Parsers must inspect date candidate distributions across the entire column before finalizing the parse mask.

### 5.3 Indian Numbering System
- Parse two-digit grouping correctly:
  - `1,00,000` = One Lakh ($10^5$)
  - `1,00,00,000` = One Crore ($10^7$)
- Stripping commas must be performed using `raw_str.replace(",", "")` after extracting clean numeric tokens.

---

## 6. Categorization & Taxonomy Invariants

The challenge mandates exactly **10 categories**. Developers and agents must not invent, alter, or subdivide these top-level categories in canonical data outputs.

```python
class CategoryEnum(str, Enum):
    SALARY = "Salary"
    FOOD = "Food"
    TRAVEL = "Travel"
    SHOPPING = "Shopping"
    BILLS = "Bills"
    EMI = "EMI"
    SUBSCRIPTIONS = "Subscriptions"
    RENT = "Rent"
    INVESTMENTS = "Investments"
    OTHER = "Other"
```

### Invariants:
1. **Case-Sensitivity:** Category strings must strictly match TitleCase: `"Food"`, not `"food"` or `"FOOD"`.
2. **The `Other` Safe Harbor:** Any transaction where classification confidence is below the minimum threshold ($<0.70$) or where ambiguous P2P transfers occur must resolve to `"Other"`, accompanied by an explainable reason. Never allow models to guess wildly.
3. **Sub-tags:** Sub-categorization (e.g., `"Food Delivery"`, `"Personal Transfer"`) is permitted **only** as metadata in a separate `sub_category: Optional[str]` field, never replacing the primary `CategoryEnum`.

---

## 7. The Zero-Hallucination Axiom & AI Contracts

### 7.1 Separation of Math and Language
```
┌─────────────────────────────────┐       ┌─────────────────────────────────┐
│     Deterministic Engine        │       │       Generative AI (LLM)       │
│  (Python, Pandas, Polars)       │       │    (Gemini 2.5 / 3.8 Flash)     │
│  • Sums, Net Savings, Rates     │  ───> │  • Natural language synthesis   │
│  • Monthly Averages, Spikes     │       │  • Human-readable narratives    │
│  • Fact Sheet Generation        │       │  • NO ARITHMETIC PERMITTED      │
└─────────────────────────────────┘       └─────────────────────────────────┘
```

1. **Strictly Prohibited:**  
   Prompting an LLM with raw transaction rows and asking: *"Calculate my total spend and savings rate."*
2. **Mandatory Pattern:**  
   Compute metrics deterministically $\to$ Build a structured `FactSheet` dictionary $\to$ Pass `FactSheet` to the LLM for narrative generation.

### 7.2 Post-Synthesis Verification Guardrail
Every generated insight must pass through `NumericVerifier`:
- Extract all numeric patterns: `(?:\₹|Rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)%?`
- Verify that every extracted number exists in the source `FactSheet` (accounting for rounding variance $\pm 0.5$).
- If an ungrounded number is detected, discard the text and fall back to the deterministic template.

---

## 8. Privacy, Security & PII Protection Guidelines

### 8.1 In-Memory Ephemeral Lifecycle
- **Zero Raw Data at Rest:** Never write raw bank statement files (`.csv`, `.pdf`) or decoded dataframes to the local file system or persistent databases.
- Statements must be processed in-memory using `io.BytesIO` or `tempfile.SpooledTemporaryFile(max_size=10MB)`.
- Explicit memory clearing triggers must be provided in the UI (`Reset Session` / `Clear Data`).

### 8.2 Mandatory Pre-LLM PII Scrubbing
Before sending any narration or merchant token to an external API (such as Gemini), the string must pass through `PIIScrubber`:

```python
# Prohibited:
llm_client.classify("UPI/DR/9820012345@paytm/RAJESH SHARMA/HDFC001/Payment")

# Mandatory:
sanitized_text = pii_scrubber.scrub(raw_narration)
# Yields: "UPI/DR/[MASKED_UPI]/[INDIVIDUAL_NAME]/[BANK_REF]/Payment"
llm_client.classify(sanitized_text)
```

### 8.3 Secrets Management
- API keys (e.g., `GEMINI_API_KEY`) must **always** be loaded via environment variables using `pydantic-settings` or `os.getenv()`.
- **Never** hardcode API keys or credentials anywhere in the repository.
- Ensure `.gitignore` explicitly includes `.env`, `.env.local`, `*.csv`, `*.xlsx`, and `*.pdf`.

---

## 9. Error Handling, Resilience & Logging Rules

### 9.1 Graceful Pipeline Degradation
A single malformed row must **never** terminate the ingestion of a 1,000-row statement.

```python
# Standard Parsing Pattern
cleaned_records: list[NormalizedTransaction] = []
corrupted_rows: list[tuple[int, str]] = []

for row_idx, raw_row in enumerate(raw_rows):
    try:
        record = transaction_cleaner.clean(raw_row)
        cleaned_records.append(record)
    except Exception as exc:
        logger.warning("Failed to clean row %d: %s", row_idx, str(exc))
        corrupted_rows.append((row_idx, str(raw_row)))
        # Continue processing remaining rows
```

### 9.2 Custom Exception Hierarchy
All application exceptions must inherit from `RupeeRadarError`:

```python
class RupeeRadarError(Exception):
    """Base exception for all RupeeRadar domain errors."""

class StatementParseError(RupeeRadarError):
    """Raised when a bank statement file structure cannot be parsed."""

class CurrencyParseError(RupeeRadarError):
    """Raised when an amount string cannot be parsed."""

class NumericVerificationError(RupeeRadarError):
    """Raised when an LLM insight fails post-synthesis mathematical verification."""
```

### 9.3 Sanitized Logging
- **Rule:** Never log raw narrations, account balances, or user identifiers in application logs.
- Use structured logging (`structlog` or standard `logging` with key-value format):
  ```python
  logger.info(
      "statement_processed",
      total_rows=len(records),
      valid_rows=len(cleaned_records),
      duration_ms=round(duration * 1000, 2),
  )
  ```

---

## 10. Testing & Quality Assurance Standards

### 10.1 Test Hierarchy & Coverage
- **Unit Tests (`tests/unit/`):** Fast, isolated tests covering individual functions (currency parser, date parser, rules engine, metrics calculator). No external network calls.
- **Integration Tests (`tests/integration/`):** End-to-end pipeline execution from CSV/XLSX input to finalized metrics and insights using synthetic datasets.
- **Performance Benchmarks (`tests/benchmarks/`):** Assert statement processing of 1,000 rows executes in $<3.0$ seconds.

### 10.2 Mocking External Services
- All tests touching `LLMFallback` or `NarrativeGenerator` must mock the external API client using `unittest.mock` or `pytest-mock`. Tests must pass without an internet connection or active API key.

### 10.3 Synthetic Test Data Invariant
- **Strict Prohibition:** Never commit real user bank statements, even if partially redacted.
- All test statements located in `data/synthetic_samples/` must be synthetically generated using `data/generator/generate_synthetic_data.py`.

---

## 11. Documentation & Git Commit Conventions

### 11.1 Conventional Commits
All commit messages must follow the [Conventional Commits](https://www.conventionalcommits.org/) specification:

```
<type>(<scope>): <short imperative summary>

[optional body explaining context and rationale]

[optional footer(s)]
```

#### Allowed Types:
- `feat`: A new user-facing feature or pipeline stage (e.g., `feat(parser): add ICICI Excel statement adapter`).
- `fix`: A bug fix (e.g., `fix(cleaner): resolve Indian comma grouping in negative amounts`).
- `refactor`: Code change that neither fixes a bug nor adds a feature.
- `perf`: A code change that improves throughput or processing speed.
- `test`: Adding missing unit tests or refactoring test suites.
- `docs`: Documentation updates or comment revisions.
- `chore`: Build process, dependency updates, or tool configurations.

### 11.2 Legal & Advisory Disclaimers
All UI headers, export reports, and generated summaries must carry the mandatory disclaimer:
> *"RupeeRadar provides automated financial analysis and categorization for informational purposes only. It does not provide certified financial, investment, legal, or tax advice."*

---

*Document Managed by: RupeeRadar Architecture & Quality Standards Team*  
*Enforcement: Automated via CI (Ruff, Mypy, Pytest) & PR Code Reviews*
