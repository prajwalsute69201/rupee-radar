# RupeeRadar: Detailed Implementation Plan

> **Document Version:** 1.0.0  
> **Target Release:** RupeeRadar v1.0 Production Prototype  
> **Source References:**  
> - [Problem_Statement.md](file:///d:/rupee-radar/Problem_Statement.md)  
> - [Architecture.md](file:///d:/rupee-radar/Architecture.md)  

---

## Table of Contents

1. [Executive Summary & Scope Baseline](#1-executive-summary--scope-baseline)
2. [Target Repository & Directory Layout](#2-target-repository--directory-layout)
3. [Phased Work Breakdown Structure (WBS)](#3-phased-work-breakdown-structure-wbs)
   - [Phase 0: Environment Setup & Foundation](#phase-0-environment-setup--foundation)
   - [Phase 1: Ingestion & Bank Statement Parser Engine](#phase-1-ingestion--bank-statement-parser-engine)
   - [Phase 2: Cleaning, Currency Normalization & Entity Resolver](#phase-2-cleaning-currency-normalization--entity-resolver)
   - [Phase 3: Multi-Tier Hybrid Categorization Engine](#phase-3-multi-tier-hybrid-categorization-engine)
   - [Phase 4: Recurring Payment & Mandate Detection Engine](#phase-4-recurring-payment--mandate-detection-engine)
   - [Phase 5: Deterministic Financial Metrics Engine](#phase-5-deterministic-financial-metrics-engine)
   - [Phase 6: Grounded Insight Synthesizer & Guardrail Validator](#phase-6-grounded-insight-synthesizer--guardrail-validator)
   - [Phase 7: Privacy, Security & PII Protection Engine](#phase-7-privacy-security--pii-protection-engine)
   - [Phase 8: Interactive UI & Presentation Layer](#phase-8-interactive-ui--presentation-layer)
   - [Phase 9: Synthetic Test Statement Generator & Test Data](#phase-9-synthetic-test-statement-generator--test-data)
   - [Phase 10: End-to-End Integration, Validation & Polish](#phase-10-end-to-end-integration-validation--polish)
4. [Implementation Milestones & Sprint Timetable](#4-implementation-milestones--sprint-timetable)
5. [Testing, QA & Benchmarking Strategy](#5-testing-qa--benchmarking-strategy)
6. [Risk Management & Mitigation Matrix](#6-risk-management--mitigation-matrix)
7. [Submission & Evaluation Compliance Checklist](#7-submission--evaluation-compliance-checklist)

---

## 1. Executive Summary & Scope Baseline

The purpose of this Implementation Plan is to translate the architectural blueprints of [Architecture.md](file:///d:/rupee-radar/Architecture.md) into concrete, step-by-step engineering tasks, module boundaries, data contracts, and verification gates to deliver a robust, evaluation-ready **RupeeRadar** prototype.

### Core Objectives & Non-Negotiables

- **100% Deterministic Financial Arithmetic:** No LLM calculation of financial totals or rates.
- **10 Category Taxonomy:** Food, Travel, Shopping, Bills, EMI, Subscriptions, Salary, Rent, Investments, and Other.
- **Multi-Tier Categorization Cascade:** Tier 1 (Rules/Regex) $\to$ Tier 2 (Brand Dictionary) $\to$ Tier 3 (Embedding/ML) $\to$ Tier 4 (Structured LLM fallback).
- **Ephemeral & Local-First Processing:** Zero raw statement persistence; pre-LLM PII scrubbing.
- **Grounded Insights:** Minimum 3 human-readable insights with 100% numeric fidelity verification against source data.
- **Interactive UI + Report Export:** Responsive dashboard, searchable transaction explorer, editable category overrides, and downloadable privacy-masked reports.

---

## 2. Target Repository & Directory Layout

```
d:/rupee-radar/
├── Problem_Statement.md                 # Original challenge specification
├── Architecture.md                      # System architecture document
├── implementationPlan.md                # This comprehensive engineering plan
├── README.md                            # Setup guide, run steps & design overview
├── pyproject.toml                       # Project metadata and dependencies
├── requirements.txt                     # Pinned runtime dependencies
├── .env.example                         # Environment variable template (GEMINI_API_KEY, etc.)
│
├── config/
│   ├── __init__.py
│   ├── settings.py                      # Pydantic BaseSettings (app parameters, thresholds)
│   ├── categories.yaml                  # Category definitions, tax codes, and metadata
│   └── merchants_seed.json              # Curated dictionary of Indian merchants & VPAs
│
├── src/
│   ├── __init__.py
│   ├── models/                          # Pydantic v2 schemas
│   │   ├── __init__.py
│   │   ├── transaction.py               # RawTransaction, NormalizedTransaction, CategoryEnum
│   │   ├── recurring.py                 # RecurringCommitment, CadenceEnum
│   │   ├── metrics.py                   # FinancialMetricsSummary, CategoryBreakdown
│   │   └── insights.py                  # GroundedInsight, FactSheet
│   │
│   ├── parsers/                         # Stage 1: Document Ingestion & Adapters
│   │   ├── __init__.py
│   │   ├── base.py                      # Abstract BaseStatementParser interface
│   │   ├── detector.py                  # Header sniffer & format auto-detector
│   │   ├── csv_parser.py                # CSV / TSV bank statement adapter
│   │   ├── xlsx_parser.py               # Excel (.xlsx/.xls) adapter
│   │   └── pdf_parser.py                # PDF table extractor & multi-line reconciler
│   │
│   ├── cleaners/                        # Stage 2: Data Cleaning & Normalization
│   │   ├── __init__.py
│   │   ├── currency.py                  # Indian currency & number parser (1,25,000.00)
│   │   ├── date_parser.py               # DD/MM/YYYY vs MM/DD/YYYY disambiguation
│   │   └── narration_cleaner.py         # Noise stripper & channel marker extractor
│   │
│   ├── entity_resolution/               # Stage 3: Merchant Resolution
│   │   ├── __init__.py
│   │   ├── upi_parser.py                # VPA & RRN token extractor
│   │   ├── pos_parser.py                # Card PAN fragment & POS city stripper
│   │   └── matcher.py                   # RapidFuzz brand resolver against dictionary
│   │
│   ├── categorizers/                    # Stage 4: Multi-Tier Hybrid Engine
│   │   ├── __init__.py
│   │   ├── base.py                      # Abstract Categorizer interface
│   │   ├── rules_engine.py              # Tier 1: Regex & keyword rules
│   │   ├── dictionary_lookup.py         # Tier 2: Merchant entity knowledge graph
│   │   ├── local_embedding.py           # Tier 3: Fast local semantic classifier
│   │   ├── llm_fallback.py              # Tier 4: Zero-PII Gemini structured output fallback
│   │   └── hybrid_router.py             # Cascading router & confidence aggregator
│   │
│   ├── analytics/                       # Stages 5 & 6: Recurring & Financial Metrics
│   │   ├── __init__.py
│   │   ├── recurring_detector.py        # Periodicity clustering & mandate filter
│   │   ├── metrics_calculator.py        # Cash flow, net savings, fixed vs discretionary
│   │   └── transfer_filter.py           # CC bill payment & self-transfer deduplicator
│   │
│   ├── insights/                        # Stage 7: Grounded Insight Synthesizer
│   │   ├── __init__.py
│   │   ├── fact_extractor.py            # Deterministic quantitative fact builder
│   │   ├── narrative_generator.py       # LLM narrative prompt with guardrails
│   │   └── numeric_verifier.py          # Post-synthesis anti-hallucination auditor
│   │
│   ├── security/                        # Privacy & Data Governance
│   │   ├── __init__.py
│   │   ├── pii_scrubber.py              # PAN, Phone, VPA, Account # redactor
│   │   └── ephemeral_manager.py         # In-memory buffer & zero-retention handler
│   │
│   ├── reporting/                       # Export Generation
│   │   ├── __init__.py
│   │   ├── csv_exporter.py              # Cleaned & categorized CSV exporter
│   │   ├── html_exporter.py             # Visual HTML summary generator
│   │   └── pdf_exporter.py              # WeasyPrint / ReportLab PDF export
│   │
│   └── ui/                              # Stage 8: User Interface
│       ├── __init__.py
│       ├── app.py                       # Streamlit main entrypoint
│       ├── components/                  # UI modular widgets
│       │   ├── upload_widget.py         # Drag-and-drop file upload & format status
│       │   ├── metrics_cards.py         # KPI cards (Income, Spend, Savings, Rate)
│       │   ├── charts.py                # Plotly donut, monthly spend, category trends
│       │   ├── transaction_table.py     # Searchable, filterable, editable data grid
│       │   ├── recurring_panel.py       # Fixed commitments & subscription table
│       │   ├── insights_card.py         # Human-readable insights & fact verification pill
│       │   └── privacy_toggle.py        # Mask sensitive view switch
│       └── styles.css                   # Custom CSS styling
│
├── data/                                # Sample statements for evaluation
│   ├── synthetic_samples/
│   │   ├── hdfc_sample_statement.csv
│   │   ├── sbi_sample_statement.csv
│   │   ├── icici_sample_statement.xlsx
│   │   ├── messy_mixed_statement.csv
│   │   └── ground_truth_labels.json
│   └── generator/
│       └── generate_synthetic_data.py   # Deterministic synthetic data generator script
│
└── tests/                               # Comprehensive Test Suite
    ├── __init__.py
    ├── conftest.py                      # Pytest fixtures and mock transactions
    ├── unit/
    │   ├── test_currency_parser.py
    │   ├── test_date_parser.py
    │   ├── test_narration_cleaner.py
    │   ├── test_merchant_resolver.py
    │   ├── test_categorizers.py
    │   ├── test_recurring_detector.py
    │   ├── test_metrics_calculator.py
    │   ├── test_pii_scrubber.py
    │   └── test_numeric_verifier.py
    ├── integration/
    │   ├── test_e2e_pipeline.py         # Full CSV -> Metrics -> Insights flow
    │   └── test_edge_cases.py           # Reversals, CC bill, P2P, single month
    └── benchmarks/
        └── test_performance.py          # Latency & throughput benchmarks (<3s for 1k txns)
```

---

## 3. Phased Work Breakdown Structure (WBS)

### Phase 0: Environment Setup & Foundation

**Goal:** Establish development tools, typing, linting, testing infrastructure, and core dependencies.

- [x] **Task 0.1:** Initialize Python virtual environment (Python 3.11+).
- [x] **Task 0.2:** Create `pyproject.toml` and `requirements.txt` with dependencies:
  - *Data & Math:* `pandas>=2.2.0`, `polars>=0.20.0`, `numpy>=1.26.0`, `pydantic>=2.7.0`
  - *Parsing:* `pdfplumber>=0.11.0`, `openpyxl>=3.1.2`, `python-dateutil>=2.9.0`
  - *Fuzzy & String Matching:* `rapidfuzz>=3.8.0`, `regex>=2024.4.16`
  - *AI & LLM:* `google-genai>=0.1.1` (or official Gemini SDK)
  - *UI & Visuals:* `streamlit>=1.35.0`, `plotly>=5.22.0`, `st-aggrid>=0.3.4`
  - *Export:* `weasyprint>=61.2` (or `fpdf2`/`xhtml2pdf`), `jinja2>=3.1.3`
  - *Dev/Test:* `pytest>=8.2.0`, `pytest-cov`, `ruff>=0.4.0`, `mypy>=1.10.0`
- [x] **Task 0.3:** Setup `.env.example` supporting optional `GEMINI_API_KEY` for LLM fallbacks.
- [x] **Task 0.4:** Configure code quality tools (`ruff` linting and formatting; `mypy` strict type checking).
- [x] **Task 0.5:** Build `src/models/transaction.py`, `recurring.py`, `metrics.py`, and `insights.py` to lock down canonical Pydantic schemas.

---

### Phase 1: Ingestion & Bank Statement Parser Engine

**Goal:** Ingest raw statement files (CSV, XLSX, PDF), accurately detect table headers, and output unified raw tabular rows.

- [x] **Task 1.1: Base Parser Interface (`src/parsers/base.py`):**
  - Define `BaseStatementParser` abstract class with `can_handle(stream)` and `parse(stream) -> RawStatementData`.
- [x] **Task 1.2: Header & Column Auto-Detector (`src/parsers/detector.py`):**
  - Implement heuristic Jaccard header sniffer matching synonym sets for `date`, `narration`, `withdrawal/debit`, `deposit/credit`, and `balance`.
  - Handle files with variable metadata rows (1–20 leading junk lines before the table header).
- [x] **Task 1.3: CSV/TSV Parser (`src/parsers/csv_parser.py`):**
  - Support comma, tab, and semicolon delimiters with encoding detection (`utf-8`, `latin1`, `windows-1252`).
- [x] **Task 1.4: Excel Parser (`src/parsers/xlsx_parser.py`):**
  - Parse multi-sheet files, defaulting to active sheet or largest tabular data grid.
- [x] **Task 1.5: PDF Table Reconstructor (`src/parsers/pdf_parser.py`):**
  - Extract structured tables using `pdfplumber` bounding boxes.
  - Implement line-stitch algorithm to merge multi-line narrations wrapped across rows or pages.
- [x] **Task 1.6: Unit & Integration Tests:**
  - Create test cases covering malformed headers, blank rows, and trailing disclaimer footers.

---

### Phase 2: Cleaning, Currency Normalization & Entity Resolver

**Goal:** Normalize dirty inputs into clean, typed values and extract canonical merchant/payee identities.

- [x] **Task 2.1: Indian Currency Parser (`src/cleaners/currency.py`):**
  - Implement regex parser for Indian comma grouping: handles `1,25,000.50`, `₹ 450.00`, `1200.00 Dr`, `-450.00`.
  - Resolve credit/debit sign when amounts are in a single column with a `Type` or `Dr/Cr` flag.
- [x] **Task 2.2: Date Disambiguation (`src/cleaners/date_parser.py`):**
  - Detect statement date style (`DD/MM/YYYY`, `YYYY-MM-DD`, `DD-Mon-YYYY`) by analyzing day values exceeding 12.
  - Normalize all dates to standard `datetime.date` (ISO-8601 `YYYY-MM-DD`).
- [x] **Task 2.3: Narration De-Noiser (`src/cleaners/narration_cleaner.py`):**
  - Strip bank noise tokens: `INF*`, `BIL/`, `VPS/`, `IMPS-P2A/`, `NEFT-CR-`, `POS 4521XXXXXX1234`.
  - Extract and tag payment channel: `UPI`, `Card`, `NEFT`, `IMPS`, `ACH`, `ATM`, `Other`.
- [x] **Task 2.4: UPI & POS Entity Resolver (`src/entity_resolution/`):**
  - Parse UPI strings: `UPI/DR/<RRN>/<MERCHANT>/<HANDLE>/<REMARK>` $\to$ Merchant: `MERCHANT`.
  - Parse Card transactions: strip city suffixes (`MUMBAI`, `BANGALORE`) and PAN card masks.
- [x] **Task 2.5: Fuzzy Brand Matching (`src/entity_resolution/matcher.py`):**
  - Implement `FuzzyMatcher` using RapidFuzz `WRatio` against preprocessed canonical merchant aliases.
  - Resolve truncated POS descriptors, OCR-garbled merchant names, and misspelled brand variants with $\ge 80$ threshold.

---

### Phase 3: Multi-Tier Hybrid Categorization Engine

**Goal:** Assign every transaction to one of the 10 required categories with high accuracy and explainable confidence.

- [x] **Task 3.1: Category Configuration (`config/categories.yaml`):**
  - Codify taxonomy: `Salary`, `Food`, `Travel`, `Shopping`, `Bills`, `EMI`, `Subscriptions`, `Rent`, `Investments`, `Other`.
  - Define primary and secondary keywords, merchant signatures, and directionality rules (credit vs debit).
- [x] **Task 3.2: Tier 1 - Rule & Regex Engine (`src/categorizers/rules_engine.py`):**
  - Credit rules: Salary markers (`SALARY`, `PAYROLL`, `WAGES`) $\to$ `Salary`.
  - Investment markers: `SIP`, `ZERODHA`, `GROWW`, `MUTUAL FUND`, `CAMS`, `KFINTECH` $\to$ `Investments`.
  - Mandate loan markers: `LOAN`, `EMI`, `BAJAJ FINSERV`, `HDFC LTD EMI` $\to$ `EMI`.
  - Return `CategoryResult` with `confidence: 1.0`.
- [x] **Task 3.3: Tier 2 - Merchant Knowledge Graph (`src/categorizers/dictionary_lookup.py`):**
  - Direct exact and fuzzy lookup against `merchants_seed.json`.
  - Map `Swiggy`/`Zomato` $\to$ `Food`; `Uber`/`IRCTC` $\to$ `Travel`; `Netflix`/`Spotify` $\to$ `Subscriptions`.
  - Return `CategoryResult` with `confidence: 0.95`.
- [x] **Task 3.4: Tier 3 - Local Semantic Classifier (`src/categorizers/local_embedding.py`):**
  - Lightweight TF-IDF + Logistic Regression or fast local cosine similarity classifier trained on synthetic transactions.
  - Evaluates transactions when Tier 1 & 2 yield no hit.
- [x] **Task 3.5: Tier 4 - Zero-PII Structured LLM Fallback (`src/categorizers/llm_fallback.py`):**
  - For ambiguous, low-confidence narrations ($< 0.80$), scrub all PII and query Gemini API with structured JSON output enforcing the 10-category enum.
  - Implement circuit breaker: If API fails or is offline, safely fall back to `Other` with `confidence: 0.0`.
- [x] **Task 3.6: Cascading Hybrid Router (`src/categorizers/hybrid_router.py`):**
  - Orchestrate Tier 1 $\to$ Tier 2 $\to$ Tier 3 $\to$ Tier 4.
  - Return category, confidence, and source tier for full explainability.

---

### Phase 4: Recurring Payment & Mandate Detection Engine

**Goal:** Accurately flag subscriptions, EMIs, rent, SIPs, and insurance premiums.

- [x] **Task 4.1: Mandate Keyword Identification (`src/analytics/recurring_detector.py`):**
  - Identify regulatory mandate tags: `NACH`, `ACH`, `ECS`, `MANDATE`, `AUTOPAY`, `STANDING INSTRUCTION`.
- [x] **Task 4.2: Temporal Cadence Clustering:**
  - Group transactions by `(normalized_merchant, transaction_type)`.
  - Calculate inter-transaction day delta ($\Delta t$).
  - Cluster into Monthly ($26 \le \Delta t \le 35$), Quarterly ($85 \le \Delta t \le 95$), or Annual ($350 \le \Delta t \le 375$).
- [x] **Task 4.3: Variance & Fixed vs Variable Classification:**
  - Compute coefficient of variation: $CV = \sigma / \mu$.
  - $CV \le 0.05 \implies$ Fixed Recurring (e.g., Netflix ₹649, Home EMI ₹25,000).
  - $0.05 < CV \le 0.25 \implies$ Variable Recurring (e.g., Airtel postpaid bill, electricity).
- [x] **Task 4.4: Projections & Annualized Cost:**
  - Calculate `typical_amount`, `monthly_equivalent`, and `annual_cost`.
  - Tag individual transactions with `is_recurring = True`.

---

### Phase 5: Deterministic Financial Metrics Engine

**Goal:** Compute financial metrics with 100% mathematical accuracy and eliminate double counting.

- [x] **Task 5.1: Internal Transfer & Credit Card Bill Deduplicator (`src/analytics/transfer_filter.py`):**
  - Identify credit card bill payments (`CRED`, `HDFC CC PYMT`, `SBICARD`) and self-account transfers.
  - Set `is_internal_transfer = True` to exclude them from spend and income computations.
- [x] **Task 5.2: Refund & Reversal Offsetting:**
  - Credit transactions from merchants (`REFUND`, `REVERSAL`, `SWIGGY CASHBACK`) offset expenses in the respective category rather than inflating salary/income.
- [x] **Task 5.3: Core Financial Aggregations (`src/analytics/metrics_calculator.py`):**
  - Calculate **Total Income**: Sum of `Salary` + verified external credits.
  - Calculate **Total Spend**: Sum of debits (excluding investments and internal transfers) minus refunds.
  - Calculate **Net Savings**: $\text{Income} - \text{Spend}$.
  - Calculate **Savings Rate**: $(\text{Net Savings} / \text{Income}) \times 100$.
  - Calculate **Fixed Commitments Total**: Sum of recurring EMIs, Rent, Subscriptions, and Bills.
  - Calculate **Fixed Obligation Ratio (FOR)**: $(\text{Fixed Commitments} / \text{Income}) \times 100$.
- [x] **Task 5.4: Rankings & Distributions:**
  - Top spending categories with rupee amount and percentage share.
  - Top $N$ debits and the single largest transaction.
  - Month-over-month (MoM) income, spend, and savings differentials.

---

### Phase 6: Grounded Insight Synthesizer & Guardrail Validator

**Goal:** Generate at least 3 personalized, plain-language insights grounded strictly in real transaction data.

- [x] **Task 6.1: Quantitative Fact Manifest Builder (`src/insights/fact_extractor.py`):**
  - Compile deterministic metrics into a structured dictionary:
    ```python
    fact_sheet = {
        "top_category": "Food",
        "top_category_amount": 18450.0,
        "top_category_pct": 27.2,
        "food_delivery_swiggy_zomato_total": 9200.0,
        "active_subscriptions_count": 6,
        "monthly_subscriptions_cost": 2847.0,
        "annual_subscriptions_cost": 34164.0,
        "fixed_commitments_total": 52000.0,
        "fixed_obligation_ratio_pct": 58.0,
        "largest_transaction_merchant": "XYZ Electronics",
        "largest_transaction_amount": 45000.0,
        "largest_transaction_date": "2026-10-14",
    }
    ```
- [x] **Task 6.2: Rule-Based Deterministic Template Generator:**
  - Implement zero-dependency template generator as the guaranteed primary or fallback generator (guarantees 100% test pass without network/API keys).
- [x] **Task 6.3: LLM Narrative Synthesizer (`src/insights/narrative_generator.py`):**
  - Construct strict prompt feeding only the `fact_sheet`.
  - Enforce constraint: *"Use only numbers present in the fact sheet. Do not calculate, estimate, or modify values."*
- [x] **Task 6.4: Numeric Guardrail Auditor (`src/insights/numeric_verifier.py`):**
  - Extract all numbers (integers, floats, percentages) from the generated text using regex.
  - Cross-check every extracted number against values in `fact_sheet`.
  - If any number fails verification, discard LLM response and fall back to the deterministic template.

---

### Phase 7: Privacy, Security & PII Protection Engine

**Goal:** Ensure no raw bank statement data or sensitive PII is leaked, logged, or permanently stored.

- [x] **Task 7.1: Deterministic PII Scrubber (`src/security/pii_scrubber.py`):**
  - Redact card PAN fragments (`4521XXXXXX1234` $\to$ `[CARD_REDACTED]`).
  - Redact phone numbers and mobile numbers (`[PHONE_REDACTED]`).
  - Redact account numbers (`[A/C_REDACTED]`).
  - Redact individual names in P2P UPI strings (`[PERSON]`).
- [x] **Task 7.2: Ephemeral Lifecycle Manager (`src/security/ephemeral_manager.py`):**
  - Manage in-memory file buffers with `io.BytesIO` / `tempfile.SpooledTemporaryFile`.
  - Implement session teardown hook to clean memory upon user reset.
- [x] **Task 7.3: Legal & Informational Disclaimers:**
  - Embed disclaimer banner across UI and exported reports:
    *"RupeeRadar provides informational personal finance analytics. It does not provide financial, tax, or investment advice."*

---

### Phase 8: Interactive UI & Presentation Layer

**Goal:** Build a clean, responsive, human-centered dashboard using Streamlit with rich visualization.

- [x] **Task 8.1: Layout & Styling (`src/ui/app.py`, `src/ui/styles.css`):**
  - Implement clean financial UI layout matching the wireframe in `Architecture.md`.
- [x] **Task 8.2: Upload & Validation Component (`src/ui/components/upload_widget.py`):**
  - Drag-and-drop zone for CSV, XLSX, and PDF files.
  - Real-time format validation, row count indicator, and bank format confirmation pill.
- [x] **Task 8.3: KPI Summary Cards (`src/ui/components/metrics_cards.py`):**
  - Render Total Income, Total Spend, Net Savings, and Savings Rate with conditional status coloring (e.g., Healthy green, Alert red).
- [x] **Task 8.4: Interactive Charts (`src/ui/components/charts.py`):**
  - Donut chart: Category spending breakdown.
  - Bar chart: Monthly spend trends.
  - Fixed vs Discretionary spend gauge.
- [x] **Task 8.5: Editable Transaction Data Grid (`src/ui/components/transaction_table.py`):**
  - Searchable, filterable table with column sorting.
  - Inline category editor: Selecting a new category triggers instant recalculation of metrics.
- [x] **Task 8.6: Recurring Commitments Hub (`src/ui/components/recurring_panel.py`):**
  - Dedicated table of subscriptions, EMIs, and recurring mandates with monthly and annual impacts.
- [x] **Task 8.7: Grounded Insights Display (`src/ui/components/insights_card.py`):**
  - Render top insights with bolded amounts and a "Verified against statement data" green badge.
- [x] **Task 8.8: Privacy Masking Switch (`src/ui/components/privacy_toggle.py`):**
  - Toggle button to blur all rupee amounts, merchant names, and narrations for safe screenshots.
- [x] **Task 8.9: Export Modules (`src/reporting/`):**
  - Export cleaned & categorized data to CSV.
  - Generate shareable visual HTML / PDF report summary.

---

### Phase 9: Synthetic Test Statement Generator & Test Data

**Goal:** Provide reproducible, anonymized, and realistic test datasets covering all real-world messy scenarios.

- [x] **Task 9.1: Synthetic Data Generator Script (`data/generator/generate_synthetic_data.py`):**
  - Script capable of generating 1-month, 3-month, and 12-month statements with realistic Indian narrations.
- [x] **Task 9.2: Curated Test Statement Files (`data/synthetic_samples/`):**
  - `hdfc_sample_statement.csv`: Standard HDFC format with UPI, POS, and NEFT rows.
  - `sbi_sample_statement.csv`: SBI format with mixed Indian comma formatting and separate Dr/Cr columns.
  - `icici_sample_statement.xlsx`: Multi-column Excel statement.
  - `messy_mixed_statement.csv`: Edge cases including Swiggy refund, self-transfer, credit card bill payment, and multi-line narrations.
- [x] **Task 9.3: Ground Truth Benchmark Labels (`data/synthetic_samples/ground_truth_labels.json`):**
  - Ground truth tags for automated testing of categorization accuracy and recurring detection.

---

### Phase 10: End-to-End Integration, Validation & Polish

**Goal:** Execute full system tests, benchmark performance, and verify complete compliance with challenge criteria.

- [x] **Task 10.1: Full Pipeline Integration Test (`tests/integration/test_e2e_pipeline.py`):**
  - Automated test running CSV $\to$ Parse $\to$ Clean $\to$ Categorize $\to$ Recurring $\to$ Metrics $\to$ Insights.
- [x] **Task 10.2: Edge Case Verification (`tests/integration/test_edge_cases.py`):**
  - Verify refund deduction from category spend.
  - Verify credit card bill payment exclusion.
  - Verify single-month statement handling.
- [x] **Task 10.3: Performance Benchmarking (`tests/benchmarks/test_performance.py`):**
  - Assert that 1,000 transactions are processed and rendered in $<3$ seconds.
- [x] **Task 10.4: Documentation & README:**
  - Create a production-ready `README.md` with:
    - One-command setup instructions (`pip install -r requirements.txt`).
    - Run command (`streamlit run src/ui/app.py`).
    - Architectural highlights and privacy guarantees.
    - Walkthrough using the provided sample statements.

---

## 4. Implementation Milestones & Sprint Timetable

```mermaid
gantt
    title RupeeRadar Implementation Roadmap
    dateFormat  YYYY-MM-DD
    section Foundation
    Phase 0: Environment & Schemas       :done, p0, 2026-11-23, 1d
    section Core Pipeline
    Phase 1: Ingestion & Bank Parsers    :active, p1, 2026-11-24, 2d
    Phase 2: Cleaning & Merchant Resolver:p2, 2026-11-26, 2d
    Phase 3: Hybrid Categorization Engine:p3, 2026-11-28, 2d
    section Intelligence
    Phase 4: Recurring Payment Detector  :p4, 2026-11-30, 2d
    Phase 5: Financial Metrics Engine    :p5, 2026-12-02, 1d
    Phase 6: Grounded Insight Synthesizer:p6, 2026-12-03, 2d
    section UI & Presentation
    Phase 7: PII Scrubber & Security     :p7, 2026-12-05, 1d
    Phase 8: Streamlit Dashboard & Export:p8, 2026-12-06, 3d
    section QA & Polish
    Phase 9: Synthetic Data & Benchmarks :p9, 2026-12-09, 2d
    Phase 10: E2E Testing & README Polish:p10, 2026-12-11, 2d
```

| Milestone | Target Deliverable | Completion Gate |
|:---|:---|:---|
| **M1: Core Engine Alpha** | Ingestion, Cleaning & Categorization | Can parse HDFC & SBI CSVs with >90% classification accuracy |
| **M2: Intelligence Beta** | Recurring & Financial Metrics Engine | Recurring commitments identified; metrics verified with 100% arithmetic correctness |
| **M3: Synthesis Preview** | Grounded Insights & Fact Auditor | Insights generated with all numbers verified against the statement |
| **M4: Full MVP Release** | Interactive Streamlit Dashboard | End-to-end working UI, upload, editable grid, charts, export, and privacy toggle |
| **M5: Submission Ready** | Synthetic Data, Tests, and Documentation | All tests pass; README complete; synthetic datasets verified |

---

## 5. Testing, QA & Benchmarking Strategy

```mermaid
flowchart TD
    subgraph TestPyramid ["Testing Pyramid"]
        direction TB
        E2E["End-to-End Pipeline Tests\n(tests/integration/test_e2e_pipeline.py)\nFull upload-to-insight validation"]
        EdgeTests["Edge Case Tests\n(tests/integration/test_edge_cases.py)\nReversals, CC Bills, P2P UPI, Multi-line"]
        UnitTests["Unit Test Suite\n(tests/unit/*)\nParsers, Currency, Date, Regex, Metrics, PII Scrubber"]
    end
    
    UnitTests --> EdgeTests --> E2E
```

### Automated Test Specifications

1. **Currency Parsing Unit Test:**
   - Assert `parse_indian_currency("1,25,000.50") == 125000.50`
   - Assert `parse_indian_currency("₹ 4,500.00 Dr") == (4500.00, "debit")`
2. **Date Disambiguation Unit Test:**
   - Assert `parse_date("14/10/2026") == date(2026, 10, 14)`
   - Assert `parse_date("01-Oct-2026") == date(2026, 10, 1)`
3. **Categorizer Accuracy Test:**
   - Benchmark against `data/synthetic_samples/ground_truth_labels.json` with target accuracy $\ge 95\%$.
4. **Numeric Fidelity Guardrail Test:**
   - Test LLM hallucination rejection: Feed synthetic insight containing an ungrounded number and verify rejection and fallback triggering.
5. **PII Redaction Test:**
   - Verify that all card numbers, VPAs, and mobile numbers are masked before any logging or external API call.

---

## 6. Risk Management & Mitigation Matrix

| # | Risk Description | Severity | Likelihood | Mitigation Strategy |
|:---|:---|:---:|:---:|:---|
| **R1** | **Unseen Bank Statement Formats:** New banks with custom column naming or mixed headers cause parsing errors. | High | Medium | Implement fuzzy Jaccard header detection matching multiple synonym sets; fall back to an interactive column-mapping UI dialog if confidence is low. |
| **R2** | **External LLM Latency or Rate Limiting:** Third-party LLM API slows down categorization or throws 429 errors. | Medium | Medium | Strict multi-tier cascade. Tier 1 (rules) and Tier 2 (dictionary) resolve >85% of transactions locally. Fallback uses local templates if the API is offline. |
| **R3** | **Hallucinated Financial Numbers:** Generative AI states incorrect amounts in insights. | Critical | Low | Zero arithmetic in LLMs. Fact sheet extraction followed by strict regex post-synthesis verification. Any mismatch reverts to deterministic templates. |
| **R4** | **Double-Counting CC Bills & Internal Transfers:** User pays ₹50,000 credit card bill, skewing total spend. | High | High | Explicit transfer detection (`CRED`, `CC PYMT`, `OWN A/C`) tags rows as `is_internal_transfer = True` to exclude them from spend totals. |
| **R5** | **Sensitive Data Leakage:** Bank statements containing account numbers or card PANs committed or leaked. | Critical | Low | In-memory ephemeral processing only. Automatic pre-LLM PII scrubber. Synthetic data generators for public repo commits. |

---

## 7. Submission & Evaluation Compliance Checklist

Mapped directly to the Challenge Evaluation Criteria:

- [ ] **Deliverable 1: Cleaned Transaction Data:**
  - [x] Standardized columns: Date, Clean Description, Merchant, Amount, Type, Channel, Category, Recurring Flag.
  - [x] Viewable in interactive table and downloadable as clean CSV.
- [ ] **Deliverable 2: Categorized Expenses:**
  - [x] All 10 mandatory categories supported: Food, Travel, Shopping, Bills, EMI, Subscriptions, Salary, Rent, Investments, Other.
  - [x] Category-wise totals and share percentage calculated.
- [ ] **Deliverable 3: Recurring Payment Detection:**
  - [x] Detects subscriptions, EMIs, rent, SIPs, and insurance premiums.
  - [x] Displays typical amount, cadence, and annualized commitments.
- [ ] **Deliverable 4: Spend Summary Dashboard:**
  - [x] Summary KPI cards: Total Income, Total Spend, Net Savings, Savings Rate.
  - [x] Visual category distribution chart and monthly spend trends.
  - [x] Top N transactions and largest single debit highlighted.
- [ ] **Deliverable 5: Minimum 3 Personalized, Grounded Insights:**
  - [x] Human-readable, personalized narrative observations.
  - [x] Every quoted number strictly matches underlying transaction sums.
- [ ] **Deliverable 6: Shareable Final Report:**
  - [x] Downloadable clean summary report (HTML / PDF / CSV).
  - [x] One-click privacy mask toggle for safe screenshot sharing.
- [ ] **Deliverable 7: Privacy & Security Standards:**
  - [x] Ephemeral, local-first in-memory architecture (no persistent raw data).
  - [x] PII scrubbing pipeline operational.
  - [x] Prominent informational disclaimer regarding financial advice.
- [ ] **Deliverable 8: Reproducibility & Developer Experience:**
  - [x] Comprehensive `README.md` with one-command setup.
  - [x] Synthetic sample statement files provided out of the box for immediate evaluation.

---

*Plan Author: RupeeRadar Engineering & Implementation Team*  
*Status: Ready for Execution*
