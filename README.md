# RupeeRadar

Parse Indian bank statements, categorize transactions with a tiered AI pipeline, detect recurring commitments, and generate grounded insights — with local-first privacy built in.

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Privacy: PII-Scrubbed](https://img.shields.io/badge/privacy-PII--scrubbed-blue)

> **Privacy First:** Raw bank statements never leave your machine, sensitive identifiers are scrubbed before logs or external APIs, and every financial figure is computed deterministically — never by an LLM.

[Setup](#quick-start) · [Architecture](#architecture) · [Privacy](#privacy-guarantees) · [Demo](#sample-walkthrough) · [Disclaimer](#disclaimer)

```text
+------------------------------------------------------------------------------+
|  RupeeRadar Dashboard (Placeholder — add Docs/screenshots/dashboard.png)     |
+------------------------------------------------------------------------------+
|  [Total Expenses]     [Total Income]     [Net Cashflow]     [Recurring/Yr]   |
|     Rs. 48,250           Rs. 85,000        +Rs. 36,750         Rs. 2,16,000  |
+------------------------------------+-----------------------------------------+
|  Monthly Spend Trend (Plotly)      |  Category Breakdown Donut (Plotly)      |
+------------------------------------+-----------------------------------------+
|  Editable Transaction Grid  |  Recurring Mandates Hub  |  Grounded Insights  |
+------------------------------------------------------------------------------+
```

> **Note for contributors:** Visual screenshots (`dashboard.png`, `kpi_cards.png`, `recurring_panel.png`, `insights.png`) should be captured and added to [Docs/screenshots/](Docs/screenshots/.gitkeep) before public release.

---

## What It Does

- **Statement ingestion (`CSV`, `XLSX`, text-layer `PDF`)**: Auto-detects headers across bank preambles, Indian lakh/crore comma grouping (`1,25,000.00`), accounting negatives, and `DD/MM/YYYY` vs `YYYY-MM-DD` date formats across common Indian banking formats.
- **4-tier hybrid categorization**: Routes transactions through deterministic rules/regex, a merchant/VPA knowledge graph, optional local semantic embeddings (`all-MiniLM-L6-v2`), and an optional zero-PII LLM fallback.
- **Recurring mandate detection**: Identifies `NACH`, `ECS`, `UPI AutoPay`, and `SIP` mandates with temporal cadence clustering, fixed vs. variable classification, and annualized cost projections.
- **Deterministic financial metrics**: Filters internal transfers and credit card bill payments, offsets merchant refunds against original purchases, and computes monthly totals, category/merchant rankings, and HHI concentration.
- **Grounded insights & portable exports**: Generates deterministic template insights plus optional AI-narrated summaries checked by a numeric guardrail, and exports privacy-respecting `CSV`, `JSON`, `Markdown`, and `HTML` reports.

---

## Quick Start

### Prerequisites

- **Python 3.11+** (matches `pyproject.toml`)
- *(Optional)* `GEMINI_API_KEY` for Tier 4 LLM fallback and AI narrative synthesis (the core pipeline runs offline without it)

### Install

```bash
git clone https://github.com/your-org/rupee-radar.git
cd rupee-radar
pip install -e .
```

For contributors (includes `pytest`, `pytest-cov`, `ruff`, `mypy`, `fpdf2`) or using pinned `requirements` files / `uv`:

```bash
pip install -e ".[dev]"          # Runtime + test/lint dependencies
# or:
pip install -r requirements-dev.txt && pip install -e .
# or with uv:
uv sync
```

> **Note:** `requirements.txt` pins core parsing/analytics libraries; `pip install -e .` (or `uv sync`) installs the full runtime set from `pyproject.toml`, including Streamlit (`>=1.66`) and Plotly (`>=5.18`).

### Configure Environment (Optional)

```bash
cp .env.example .env
# Optional: set GEMINI_API_KEY in .env to enable Tier 4 LLM fallback & narrative synthesis
```

### Run the Dashboard

```bash
streamlit run src/ui/app.py
```

Streamlit starts at `http://localhost:8501` by default (or the next free port such as `8502`, printed in the terminal). On first launch, the dashboard shows an upload prompt and sample-data option — follow the [Sample Walkthrough](#sample-walkthrough) below to generate and inspect realistic synthetic data in seconds.

---

## Architecture

```text
+-------------+     +-------------+     +-------------+     +--------------+
|   Upload    |---->|    Parse    |---->|    Clean    |---->|  Categorize  |
| CSV/XLSX/PDF|     |  (Phase 1)  |     |  (Phase 2)  |     |   (Phase 3)  |
+-------------+     +-------------+     +-------------+     +--------------+
                                                                    |
                                                                    v
+-------------+     +-------------+     +-------------+     +--------------+
|  Insights   |<----|    Facts    |<----|  Analytics  |<----|    Filter    |
|  (Phase 6)  |     |  (Phase 6)  |     |  (Phases 4-5|     |   (Phase 5)  |
+-------------+     +-------------+     +-------------+     +--------------+
```

### Tiered Categorization Cascade

| Tier | Method | Cost | Latency | When It Fires |
|---|---|---|---|---|
| **1** | Rules + regex (`config/categories.yaml`) | ~0 | `< 1ms` | Known narration patterns & rails |
| **2** | Merchant knowledge graph (VPA + fuzzy aliases) | ~0 | `< 1ms` | Recognized Indian merchants & VPAs |
| **3** | Local semantic embeddings (MiniLM) | ~0 | `~10ms` | Unmatched narrations (local CPU) |
| **4** | LLM (`Gemini`, verified, opt-in) | API cost | `~2s` | Novel narrations when `GEMINI_API_KEY` is set |

- **Short-circuit routing**: The hybrid router (`src/categorizers/hybrid_router.py`) stops at the first tier meeting its confidence threshold. Over 90% of standard transactions resolve deterministically in Tiers 1–2.
- **Grounded insight verification**: All totals, percentages, rankings, and recurring projections are computed deterministically (`FactExtractor`) before any LLM sees them. `NumericVerifier` inspects every number in an AI narrative against the `FactManifest` and falls back to deterministic templates if any number cannot be verified. The LLM narrates; it does not compute.

For deeper system design details, see [Docs/Architecture.md](Docs/Architecture.md).

---

## Privacy Guarantees

RupeeRadar is engineered around local-first processing and DPDP Act 2023 data-minimization principles (stated as architectural design controls, not a legal certification):

- **Deterministic PII scrubbing** (`src/security/pii_scrubber.py`): Redacts UPI VPAs, UTRs/RRNs, bank account numbers, IFSC codes, card masks, phone numbers, PAN, and Aadhaar numbers before text reaches logs, tables, exports, or Tier 4 APIs.
- **Ephemeral memory lifecycle** (`src/security/ephemeral_manager.py`): Uploaded statements are processed in memory and raw narrations are cleared immediately after scrubbing via scoped context managers.
- **Zero-PII LLM fallback** (`src/categorizers/llm_fallback.py`): Tier 4 transmits only pre-scrubbed narrations and pre-aggregated, PII-free `FactManifest` dictionaries. For production use with external LLMs, use a paid Gemini API tier or Vertex AI where prompt-logging/training opt-out applies rather than free-tier consumer keys.
- **Numeric guardrail** (`src/insights/numeric_verifier.py`): Rejects and suppresses any AI-generated text containing ungrounded figures.
- **One-click Privacy Mode** (`src/ui/components/privacy_toggle.py`): Masks rupee amounts, merchant names, and dates across the dashboard and blocks non-scrubbed exports while active. Privacy mode intentionally resets on page reload.

### What RupeeRadar Does NOT Do

- Does **not** upload raw statement files to any server — parsing, cleaning, analytics, and rendering run locally.
- Does **not** persist uploaded transaction history to a database across sessions.
- Does **not** require `GEMINI_API_KEY` — without it, the pipeline runs offline using Tiers 1–3 and deterministic template insights.

---

## Sample Walkthrough

Run the full analytics pipeline without uploading personal bank data using synthetic statements generated by `data/generator/generate_synthetic_data.py`:

**Step 1 — Generate a 12-month synthetic CSV statement:**

```bash
python data/generator/generate_synthetic_data.py \
  --profile salaried_urban \
  --months 12 \
  --seed 42 \
  --output data/synthetic/sample_statement.csv
```

*(Alternatively, use any curated fixture in `data/synthetic_samples/csv/`, such as `simple_valid.csv`.)*

**Step 2 — Launch the Streamlit dashboard:**

```bash
streamlit run src/ui/app.py
```

**Step 3 — Upload `data/synthetic/sample_statement.csv`** using the sidebar file uploader.

**Step 4 — Explore the analytics workspace:**

- **KPI Cards** *(placeholder screenshot: `Docs/screenshots/kpi_cards.png`)*: Total expenses, total income, net cashflow, and annualized recurring commitments formatted in Indian numbering (`L` / `Cr`).
- **Interactive Charts**: Monthly income vs. expense trend line, category breakdown donut, and top merchant rankings.
- **Transaction Table**: Searchable, filterable, inline-editable grid where category or merchant fixes recalculate downstream analytics.
- **Recurring Hub** *(placeholder screenshot: `Docs/screenshots/recurring_panel.png`)*: Detected NACH/AutoPay/SIP series with monthly/annual impact and false-positive dismissal.
- **Insights** *(placeholder screenshot: `Docs/screenshots/insights.png`)*: Deterministic computed insights paired with optional verified AI narrative badges.

**Step 5 — Export reports**: Download privacy-scrubbed `CSV`, `JSON` (`FactManifest`), `Markdown`, or self-contained print/PDF-ready `HTML` summaries from the export menu.

---

## Testing

```bash
pytest                                      # Full unit + integration suite
pytest -m "not slow"                        # Fast CI tests only
RUN_BENCHMARKS=1 pytest tests/benchmarks/   # Performance benchmarks (1,000+ txns)
```

Code coverage & static checks:

```bash
pytest --cov=src --cov-report=term-missing
ruff check . && ruff format --check . && mypy src
```

- **Performance target**: The deterministic pipeline (Tiers 1–2, parse through template insights) is benchmarked in `tests/benchmarks/test_performance.py` to process 1,000+ transactions in under 3 seconds.
- **Ground truth labels**: Categorization accuracy is validated against curated synthetic labels in `data/synthetic_samples/ground_truth_labels.json`.

---

## Project Structure

```text
config/
  categories.yaml           # Human-editable categorization rules
data/
  generator/                # Reproducible synthetic Indian statement generator
  synthetic_samples/        # Curated CSV/XLSX/PDF fixtures & ground truth labels
src/
  models/                   # Pydantic v2 canonical schemas
  parsers/                  # CSV, XLSX, and text-layer PDF statement parsers
  cleaners/                 # Indian currency, date, and narration cleaners
  entity_resolution/        # Merchant alias & RapidFuzz resolver
  categorizers/             # 4-tier hybrid categorization cascade
  analytics/                # Transfer filter, refund offsetter, recurring, metrics, rankings
  insights/                 # Fact manifest, deterministic templates, LLM narrator, verifier
  security/                 # Deterministic PII scrubber & ephemeral memory manager
  legal/                    # Versioned SEBI, AI, DPDP, and market-risk disclaimers
  reporting/                # CSV, JSON, Markdown, and HTML exporters
  ui/                       # Streamlit app & modular dashboard components
tests/
  unit/                     # Per-module unit tests
  integration/              # End-to-end pipeline & edge-case tests
  benchmarks/               # 1,000-transaction latency & scaling benchmarks
```

---

## Configuration

- **`.env`** *(copied from `.env.example`)*:
  - `GEMINI_API_KEY` *(optional)* — enables Tier 4 LLM categorization fallback and AI narrative synthesis (use a paid API tier or Vertex AI for production financial data).
  - `LOG_LEVEL` *(optional)* — `DEBUG`, `INFO`, `WARNING`, or `ERROR`.
- **`config/categories.yaml`**: Declarative rule priorities and merchant keyword patterns editable without modifying Python code.
- **`.streamlit/config.toml`**: UI theme palette, typography, and headless server defaults.

---

## Disclaimer

- **SEBI Registration Status**: This tool is not registered with the Securities and Exchange Board of India (SEBI) as an Investment Adviser under the SEBI (Investment Advisers) Regulations, 2013, or as a Research Analyst under the SEBI (Research Analysts) Regulations, 2014. Nothing produced by this tool constitutes personalized financial, investment, tax, or legal advice, nor a recommendation to buy or sell securities.
- **Market Risk**: Investments in the securities market are subject to market risks. Past performance is not indicative of future results.
- **AI Usage Disclosure**: Optional AI components (Tier 3 embeddings and Tier 4 LLM) assist with categorization and narrative synthesis. All quantitative figures are computed deterministically and verified against source transactions before display.
- **DPDP Act 2023**: Personal financial data processing is designed around data minimization and local ephemeral handling (see [Privacy Guarantees](#privacy-guarantees); full privacy documentation should be placed in `PRIVACY.md` before public hosting).
- **Accuracy**: Output is best-effort; always verify figures against official bank statements before making financial decisions.

Canonical, versioned disclaimer strings live in [src/legal/disclaimers.py](src/legal/disclaimers.py) and are rendered in the application footer and all exported reports.

---

## License

Licensed under the MIT License (see [pyproject.toml](pyproject.toml)). All committed statement fixtures and generated examples are strictly synthetic — no real bank statements or personal PII are stored in this repository.

---

## Contributing

Contributions are welcome. Before opening a pull request, ensure formatting, linting, strict type checking, and tests pass (`ruff check .`, `ruff format --check .`, `mypy src`, `pytest`). See [Docs/Architecture.md](Docs/Architecture.md) for system boundaries and data contracts.
