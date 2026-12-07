# RupeeRadar: System Architecture Document

> **Version:** 1.0.0  
> **Status:** Approved / Architecture Baseline  
> **Target Audience:** Engineering, AI/ML Engineers, Product Architects, Security & Compliance Teams  

---

## Table of Contents

1. [Executive Summary & Design Philosophy](#1-executive-summary--design-philosophy)
2. [System Objectives & Quality Attributes](#2-system-objectives--quality-attributes)
3. [High-Level Architecture (C4 Model)](#3-high-level-architecture-c4-model)
   - [3.1 System Context (Level 1)](#31-system-context-level-1)
   - [3.2 Container Architecture (Level 2)](#32-container-architecture-level-2)
   - [3.3 Component Architecture (Level 3)](#33-component-architecture-level-3)
4. [End-to-End Processing Pipeline](#4-end-to-end-processing-pipeline)
   - [Stage 1: Document Ingestion & Parser Adapter](#stage-1-document-ingestion--parser-adapter)
   - [Stage 2: Sanitization & Cleaning Engine](#stage-2-sanitization--cleaning-engine)
   - [Stage 3: Merchant Extraction & Entity Resolution](#stage-3-merchant-extraction--entity-resolution)
   - [Stage 4: Multi-Tier Hybrid Categorization Engine](#stage-4-multi-tier-hybrid-categorization-engine)
   - [Stage 5: Recurring Payment & Mandate Detection](#stage-5-recurring-payment--mandate-detection)
   - [Stage 6: Deterministic Financial Metrics Engine](#stage-6-deterministic-financial-metrics-engine)
   - [Stage 7: Grounded Insight Synthesizer](#stage-7-grounded-insight-synthesizer)
5. [Canonical Data Models & Schemas](#5-canonical-data-models--schemas)
6. [Privacy, Security & PII Protection Architecture](#6-privacy-security--pii-protection-architecture)
   - [6.1 PII Masking & Redaction Pipeline](#61-pii-masking--redaction-pipeline)
   - [6.2 Zero-Retention Data Lifecycle](#62-zero-retention-data-lifecycle)
   - [6.3 Security Boundaries & Threat Modeling](#63-security-boundaries--threat-modeling)
7. [Technology Stack & Architectural Decision Records (ADRs)](#7-technology-stack--architectural-decision-records-adrs)
8. [Edge Case Handling & Financial Domain Logic](#8-edge-case-handling--financial-domain-logic)
9. [User Experience & Presentation Layer](#9-user-experience--presentation-layer)
10. [Deployment & Operational Architecture](#10-deployment--operational-architecture)
11. [Extensibility & Stretch Roadmap](#11-extensibility--stretch-roadmap)

---

## 1. Executive Summary & Design Philosophy

**RupeeRadar** is an intelligent, privacy-first personal finance platform engineered to ingest unstructured, noisy bank statement files (CSV, XLSX, PDF) and transform them into verifiable, human-actionable financial intelligence.

### Core Architectural Axioms

1. **Deterministic Arithmetic vs. Stochastic Language Processing (The Zero-Hallucination Axiom):**  
   Financial numbers (totals, balances, savings rates, averages) must *never* be computed by Large Language Models. All math is strictly deterministic, calculated by Python/Pandas core engines. LLMs are restricted strictly to unstructured text categorization fallbacks and conversational narrative generation over pre-computed aggregations.
2. **Local-First & Data Minimization by Default:**  
   Financial statements contain high-risk Personally Identifiable Information (PII) including account numbers, home addresses, phone numbers, and salary references. RupeeRadar implements an in-memory, ephemeral lifecycle with automated pre-LLM PII scrubbing.
3. **Pluggable & Extensible Pipeline Architecture:**  
   Every processing stage (Ingestion, Cleaning, Categorization, Recurring Detection, Analytics, Insights) is decoupled via abstract interfaces, ensuring independent testability, modular extensibility for new bank formats, and interchangeable classification models.

---

## 2. System Objectives & Quality Attributes

| Attribute | Specification | Implementation Strategy |
|:---|:---|:---|
| **Accuracy** | >95% categorization precision on common Indian merchants; 100% arithmetic accuracy | Deterministic rules + curated Indian merchant dictionary + strict math engine |
| **Throughput & Latency** | Parse and analyze 1,000 transactions in <3 seconds | Vectorized Pandas operations, compiled regular expressions, caching |
| **Resilience** | Graceful degradation on corrupted rows, multi-line narrations, and unknown banks | Flexible column mapper with heuristics fallback to `Other` category |
| **Privacy** | Zero persistent storage of raw statements; sanitization before external API calls | Ephemeral session memory; client-side/in-memory PII redactor |
| **Auditability** | 100% trace-back from summary metrics to individual statement rows | Every aggregated metric preserves a list of foreign key references to raw line items |

---

## 3. High-Level Architecture (C4 Model)

### 3.1 System Context (Level 1)

```mermaid
flowchart TD
    User["👤 Salaried Professional / User"]
    
    subgraph RupeeRadarBoundary ["RupeeRadar System"]
        RR["RupeeRadar Application\n(Web UI + Processing Engine)"]
    end
    
    BankDoc["📄 Bank Statement Files\n(HDFC, ICICI, SBI, Axis, etc. - CSV/PDF)"]
    LLM_API["🤖 External LLM Provider\n(Gemini / OpenAI - Strict Fallback Only)"]
    ReportOut["📊 Interactive Dashboard & Exported Reports\n(PDF / HTML / Clean CSV)"]
    
    User -->|"1. Uploads Statement"| BankDoc
    BankDoc -->|"Input Stream"| RR
    RR <-->|"Sanitized Narration Fallback\n& Insight Polishing (Zero PII)"| LLM_API
    RR -->|"Presents Insights & Analytics"| ReportOut
    ReportOut -->|"Empowered Financial Decisions"| User
```

### 3.2 Container Architecture (Level 2)

```mermaid
flowchart TB
    subgraph ClientBrowser ["Client Browser / Presentation"]
        UI["Web Frontend\n(Streamlit / React SPA)\n• Upload Zone\n• Metrics Cards & Charts\n• Editable Transaction Grid\n• Recurring Commitments\n• Privacy-Masked Export"]
    end

    subgraph RupeeRadarBackend ["RupeeRadar Application Server (Python 3.11+)"]
        API["API / Orchestration Layer\n(FastAPI / Streamlit Controller)"]
        
        subgraph PipelineEngine ["Core Analysis Pipeline"]
            Parser["1. Ingestion & Format Adapter"]
            Cleaner["2. Sanitization & Normalizer"]
            EntityExt["3. Merchant & Entity Resolver"]
            Categorizer["4. Hybrid Categorization Engine"]
            Recurring["5. Recurring Payment Detector"]
            Metrics["6. Deterministic Metrics Engine"]
            Insights["7. Grounded Insight Synthesizer"]
        end

        PIIScrubber["🔒 PII Sanitizer & Masker"]
        LocalStore["💾 Ephemeral Session Cache\n(In-Memory / Redis / Local Session)"]
    end

    subgraph ExternalServices ["External Intelligence (Optional / Opt-in)"]
        LLM["Cloud LLM Service\n(Gemini 2.5 Flash / 3.8 Flash)\n*Only receives sanitized tokens*"]
    end

    UI -->|"Multipart File Upload"| API
    API -->|"Stream Buffer"| Parser
    Parser --> Cleaner --> EntityExt --> Categorizer --> Recurring --> Metrics --> Insights
    Insights -->|"Structured State"| LocalStore
    LocalStore -->|"JSON / DataFrames"| API
    API -->|"Reactive UI State"| UI
    
    Categorizer -.->|"Sanitized Unknowns"| PIIScrubber
    Insights -.->|"Aggregated Fact Sheets"| PIIScrubber
    PIIScrubber <-->|"Strict Structured Prompts"| LLM
```

### 3.3 Component Architecture (Level 3)

The internal engine is divided into modular subsystems, each maintaining single-responsibility and dependency inversion:

```mermaid
classDiagram
    class StatementParserAdapter {
        <<interface>>
        +can_handle(file_stream) bool
        +parse(file_stream) RawStatementData
    }
    class CSVParserAdapter {
        +detect_header_row()
        +map_columns()
    }
    class PDFParserAdapter {
        +extract_tables()
        +repair_multiline_narrations()
    }
    StatementParserAdapter <|-- CSVParserAdapter
    StatementParserAdapter <|-- PDFParserAdapter

    class TransactionCleaner {
        +normalize_dates()
        +parse_indian_currency()
        +detect_transaction_type()
        +strip_noise()
    }

    class MerchantResolver {
        +extract_upi_vpa()
        +extract_pos_terminal()
        +normalize_merchant_name()
    }

    class HybridCategorizer {
        -RuleEngine rule_engine
        -MerchantDictionary merchant_dict
        -EmbeddingClassifier ml_classifier
        -LLMFallbackHandler llm_fallback
        +categorize(transaction) CategoryResult
    }

    class RecurringDetector {
        +detect_cadence()
        +cluster_by_merchant_and_amount()
        +filter_mandate_keywords()
    }

    class FinancialMetricsEngine {
        +calculate_cashflow()
        +compute_burn_rate()
        +compute_fixed_vs_discretionary()
        +get_top_spends()
    }

    class InsightSynthesizer {
        +generate_fact_manifest()
        +synthesize_narratives()
        +verify_numeric_fidelity()
    }

    StatementParserAdapter --> TransactionCleaner
    TransactionCleaner --> MerchantResolver
    MerchantResolver --> HybridCategorizer
    HybridCategorizer --> RecurringDetector
    RecurringDetector --> FinancialMetricsEngine
    FinancialMetricsEngine --> InsightSynthesizer
```

---

## 4. End-to-End Processing Pipeline

```mermaid
sequenceDiagram
    autonumber
    actor User as User
    participant Ingest as Stage 1: Ingestion
    participant Clean as Stage 2: Cleaning
    participant Entity as Stage 3: Entity Resolver
    participant Cat as Stage 4: Categorizer
    participant Recur as Stage 5: Recurring
    participant Metric as Stage 6: Metrics
    participant Ins as Stage 7: Insights
    participant View as Presentation

    User->>Ingest: Upload Statement (CSV/XLSX/PDF)
    Ingest->>Ingest: Auto-detect bank format & metadata headers
    Ingest->>Clean: Standardized Raw Rows
    Clean->>Clean: Normalize INR numbers (1,25,000.00), Dates (ISO)
    Clean->>Entity: Cleaned Descriptions & Amount Types
    Entity->>Entity: De-noise UPI/POS/NEFT & Resolve Brand (Swiggy, Netflix)
    Entity->>Cat: Normalized Transactions
    Cat->>Cat: Tier 1 Rules -> Tier 2 Dictionary -> Tier 3 ML/LLM
    Cat->>Recur: Categorized Dataset
    Recur->>Recur: Cluster temporal frequencies (Monthly, Quarterly, Mandates)
    Recur->>Metric: Tagged Dataset (with is_recurring flags)
    Metric->>Metric: Compute Totals, Net Savings, MoM Trends, Fixed/Discretionary
    Metric->>Ins: Deterministic Fact Sheet
    Ins->>Ins: Synthesize Data-Grounded Narrative + Verify Numbers
    Ins->>View: Render Dashboard, Visuals & Reports
    View->>User: Interactive Visual Analytics & Export
```

### Stage 1: Document Ingestion & Parser Adapter

#### Functional Goals
- Accept `.csv`, `.xlsx`, `.pdf` bank statements from major Indian banks (HDFC, SBI, ICICI, Axis, Kotak, etc.).
- Intelligently locate table headers, ignoring account summaries, greeting headers, and disclaimer footers.
- Stitch broken multi-line narrations into single contiguous transaction records.

#### Architectural Mechanics
1. **Header Sniffer:** Computes a fuzzy Jaccard similarity score across candidate rows against canonical column synonyms:
   - *Date synonyms:* `['date', 'txn date', 'transaction date', 'value date']`
   - *Narration synonyms:* `['narration', 'description', 'transaction remarks', 'particulars']`
   - *Debit synonyms:* `['debit', 'withdrawal', 'dr', 'withdrawal amt']`
   - *Credit synonyms:* `['credit', 'deposit', 'cr', 'deposit amt']`
   - *Balance synonyms:* `['balance', 'closing balance', 'running balance']`
2. **PDF Table Reconstructor:** Uses structural bounding-box analysis (`pdfplumber` / PyMuPDF) to extract tabular grids. When rows span across page boundaries, the adapter reconciles line continuation by validating date cell availability.

### Stage 2: Sanitization & Cleaning Engine

#### Functional Goals
- Convert varied, messy string inputs into clean scalar types.
- Correctly parse Indian financial notation and signed amount representations.

#### Normalization Pipeline
1. **Indian Currency Parser:**
   - Strips non-numeric characters except decimal points and signs: `₹`, `Rs.`, `INR`, spaces.
   - Handles the Indian numbering system containing two-digit clusters after the thousands separator (e.g., `12,50,000.50` $\to$ `1250000.50`).
   - Normalizes trailing Dr/Cr indicators (e.g., `5,000.00 (Dr)` $\to$ `Amount: 5000.00, Type: debit`).
2. **Date Parser:**
   - Analyzes column distribution to disambiguate `DD/MM/YYYY` vs `MM/DD/YYYY` (crucial in Indian statements which predominantly employ `DD/MM/YYYY` or `DD-Mon-YYYY`).
   - Standardizes output into ISO-8601 (`YYYY-MM-DD`).
3. **Transaction Flow Disambiguation:**
   - Detects whether the file uses separate Debit/Credit columns or a unified Amount column with a Sign/Direction column.
   - Enforces invariant: `Amount >= 0.00`, with an explicit `type: "debit" | "credit"`.

### Stage 3: Merchant Extraction & Entity Resolution

Bank statement narrations are heavily obfuscated with channel codes, transaction reference numbers, terminal IDs, and VPA identifiers.

#### De-Noising & Regex Grammar

```mermaid
flowchart LR
    Raw["UPI/DR/403812345678/SWIGGY/okaxis/Payment"]
    
    subgraph ExtractionPipeline ["De-noising Pipeline"]
        direction TB
        P1["Channel Stripper\n(UPI/DR, POS, NEFT, IMPS, ACH)"]
        P2["Ref/PAN Stripper\n(RRN: 403812345678, Card: 4521XXXXXX1234)"]
        P3["VPA Segment Extractor\n(SWIGGY, okaxis)"]
        P4["Entity Normalizer\n(Match against Canonical Brand Index)"]
    end

    Resolved["Clean Merchant: 'Swiggy'\nChannel: 'UPI'"]

    Raw --> P1 --> P2 --> P3 --> P4 --> Resolved
```

- **UPI Narration Parsing:**
  - Pattern: `UPI/(DR|CR)/<RRN>/<MERCHANT_OR_NAME>/<VPA_HANDLE>/<REMARKS>`
  - Extracts both the entity token and channel metadata.
- **Card / POS Narration Parsing:**
  - Pattern: `(POS|E-COM)\s+(?<card_pan>\d{4,6}X+\d{4})\s+(?<merchant>[A-Z0-9\s]+?)(?:\s+(?:IN|MUMBAI|BANGALORE))?$`
  - Extracts the merchant entity and strips masked card digits and regional tags.
- **Corporate Auto-Debits / NACH / Mandates:**
  - Pattern: `(NACH|ACH|ECS|CMS)\s*[-/]\s*(?<merchant>[A-Z\s]+?)(?:[-/]\s*MUM|\d+)`
- **Fuzzy Brand Resolution:**
  - Canonical dictionary maps aliases: `{"SWIGGY", "SWIGGY BANGALORE", "SWIGGY IN", "BUNDL TECH"} -> "Swiggy"`.
  - RapidFuzz Levenshtein scoring (threshold: $\ge 88$) matches minor lexical variants.

### Stage 4: Multi-Tier Hybrid Categorization Engine

To deliver high accuracy, zero latency for common transactions, and resilience against novel narrations, RupeeRadar implements a **4-tier cascading classifier**:

```mermaid
flowchart TD
    Tx["Incoming Normalized Transaction"] --> T1{"Tier 1: Explicit Rule & Regex Engine"}
    T1 -- Matched --> R1["Assigned Category (Confidence: 1.0)"]
    T1 -- Unmatched --> T2{"Tier 2: Indian Merchant Knowledge Graph"}
    T2 -- Matched --> R2["Assigned Category (Confidence: 0.95)"]
    T2 -- Unmatched --> T3{"Tier 3: Local Semantic Embeddings / ML"}
    T3 -- Confidence >= 0.80 --> R3["Assigned Category (Confidence: Score)"]
    T3 -- Confidence < 0.80 --> T4{"Tier 4: Structured LLM Fallback (Zero-PII)"}
    T4 -- Success --> R4["Assigned Category (Confidence: LLM Score)"]
    T4 -- Failure / Offline --> R5["Category: 'Other' (Confidence: 0.0)"]
```

#### Taxonomy of 10 Mandatory Categories
1. **Salary:** Regular monthly payroll credits, bonuses, direct employer remittances.
2. **Food:** Restaurants, dining, quick-service, groceries, food delivery apps (Swiggy, Zomato, Zepto, Blinkit).
3. **Travel:** Flight tickets, cab rides (Uber, Ola), rail booking (IRCTC), fuel stations, metro cards.
4. **Shopping:** E-commerce (Amazon, Flipkart, Myntra), retail clothing, electronics stores.
5. **Bills:** Electricity, piped gas, broadband, telecom recharge (Airtel, Jio), water bills.
6. **EMI:** Bank loan installments, consumer financing (HDFC Loan, Bajaj Finserv, Credit Card EMIs).
7. **Subscriptions:** Digital recurring content & SaaS (Netflix, Spotify, YouTube Premium, iCloud).
8. **Rent:** Monthly residential transfers to landlords, housing society maintenance charges.
9. **Investments:** Mutual fund SIPs, brokerage accounts (Zerodha, Groww), fixed/recurring deposits.
10. **Other:** Uncategorized, P2P personal transfers, miscellaneous cash withdrawals.

#### Fallback Safeguard
If all tiers fail or network is unavailable, the engine assigns `Other` with a `confidence: 0.0` and flags the record for user review in the UI.

### Stage 5: Recurring Payment & Mandate Detection

Recurring commitments (fixed liabilities) require proactive identification to segregate fixed vs. discretionary expenditure.

#### Detection Algorithm
1. **Mandate Keyword Filter (High Confidence):**  
   Narration contains explicit mandate markers: `['NACH', 'ACH', 'ECS', 'MANDATE', 'AUTOPAY', 'SIP', 'EMI']`.
2. **Temporal Cadence Clustering:**  
   Transactions grouped by `(normalized_merchant, transaction_type)`:
   - **Periodicity Test:** Calculate inter-arrival intervals $\Delta t_i = t_{i} - t_{i-1}$ in days.
     - *Monthly:* $26 \le \Delta t \le 35$ days.
     - *Quarterly:* $85 \le \Delta t \le 95$ days.
     - *Annual:* $350 \le \Delta t \le 375$ days.
   - **Amount Variance Test:** Evaluate coefficient of variation $CV = \frac{\sigma}{\mu}$:
     - If $CV \le 0.05$ (e.g. constant subscription or EMI): Classified as **Fixed Recurring**.
     - If $0.05 < CV \le 0.25$ and keyword matches (e.g. variable utility bills): Classified as **Variable Recurring**.
3. **Output Metadata:** Calculates `frequency`, `typical_amount`, `annualized_impact`, and `next_expected_date`.

### Stage 6: Deterministic Financial Metrics Engine

All metrics are evaluated via deterministic vector algebra. Double counting is eliminated by categorizing internal movements.

```mermaid
flowchart TD
    AllTx["All Parsed Transactions"] --> Filter{"Filter Transaction Type"}
    
    Filter -->|"Internal Transfers / Self-Transfers / CC Bill Payments"| Neutral["Excluded from Income & Spend\n(Flagged as Internal Balance Neutral)"]
    Filter -->|"Credits & Reversals"| IncomePipeline
    Filter -->|"Debits"| SpendPipeline

    subgraph IncomePipeline ["Income Engine"]
        SalaryCreds["Salary & Professional Credits"] --> TotalIncome["Total Net Income"]
        Refunds["Merchant Refunds / Reversals"] --> OffsetSpend["Offsets Specific Category Spend"]
    end

    subgraph SpendPipeline ["Spend Engine"]
        InvestDebits["Investment Debits (SIP/Stocks)"] --> WealthAccum["Investments Total"]
        Discretionary["Food, Shopping, Travel, Other"] --> DiscSpend["Discretionary Spend"]
        Fixed["Rent, EMI, Subscriptions, Bills"] --> FixedSpend["Fixed Commitments"]
        DiscSpend & FixedSpend --> TotalSpend["Total True Spend"]
    end

    TotalIncome & TotalSpend --> Savings["Net Savings = Total Income - Total Spend"]
    Savings & TotalIncome --> Rate["Savings Rate = (Net Savings / Total Income) * 100"]
```

#### Core Metric Formulations
- **Net Income ($I$):** $\sum \text{Credits}_{\text{income\_categories}} - \text{Reversals}$
- **True Spend ($S$):** $\sum \text{Debits}_{\text{expense\_categories}} - \sum \text{Refunds}$ *(Investments excluded from spend to prevent penalizing wealth creation).*
- **Net Savings:** $I - S$
- **Savings Rate ($\%$):** $\frac{I - S}{I} \times 100$
- **Fixed Obligation Ratio ($FOR$):** $\frac{\text{Rent} + \text{EMI} + \text{Subscriptions} + \text{Mandatory Bills}}{I} \times 100$

### Stage 7: Grounded Insight Synthesizer

#### Strict Verification Guardrail
To ensure zero hallucination, the insight pipeline uses a two-phase architecture:
1. **Fact Sheet Extraction:** Deterministic engine outputs a validated dictionary of analytical truths (e.g., `{"top_category": "Food", "top_category_amount": 18450, "top_category_pct": 27.2, "food_delivery_subtotal": 9200}`).
2. **Narrative Generation:** The LLM is provided **only** the Fact Sheet (no raw PII) with a strict zero-shot contract:
   > *"Synthesize natural, professional financial observations using ONLY the numbers provided in the input table. Do not compute, estimate, or modify any numeric value."*
3. **Post-Synthesis Number Verification:** A regex scanner scans the generated text and verifies that **every numeric token** exists within the input Fact Sheet. If an ungrounded number is detected, the pipeline automatically rejects the LLM text and falls back to deterministic rule-based template generation.

---

## 5. Canonical Data Models & Schemas

The system uses standard Pydantic models for type safety, validation, and serialization.

```python
from datetime import date
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field

class TransactionType(str, Enum):
    DEBIT = "debit"
    CREDIT = "credit"

class ChannelType(str, Enum):
    UPI = "UPI"
    CARD = "Card"
    NEFT = "NEFT"
    IMPS = "IMPS"
    RTGS = "RTGS"
    ACH = "ACH/NACH"
    ATM = "ATM"
    OTHER = "Other"

class CategoryEnum(str, Enum):
    FOOD = "Food"
    TRAVEL = "Travel"
    SHOPPING = "Shopping"
    BILLS = "Bills"
    EMI = "EMI"
    SUBSCRIPTIONS = "Subscriptions"
    SALARY = "Salary"
    RENT = "Rent"
    INVESTMENTS = "Investments"
    OTHER = "Other"

class NormalizedTransaction(BaseModel):
    id: str = Field(description="Unique SHA-256 hash of line contents")
    date: date = Field(description="Normalized ISO transaction date")
    raw_narration: str = Field(description="Original statement narration for auditability")
    clean_narration: str = Field(description="Sanitized narration with noise stripped")
    merchant: str = Field(description="Normalized canonical merchant or payee name")
    amount: float = Field(ge=0.0, description="Absolute transaction amount")
    type: TransactionType = Field(description="Debit or Credit indicator")
    balance: Optional[float] = Field(default=None, description="Running balance post-transaction")
    channel: ChannelType = Field(description="Detected payment rails")
    category: CategoryEnum = Field(description="Assigned spending or income category")
    is_recurring: bool = Field(default=False, description="Flag for detected recurring cadence")
    is_internal_transfer: bool = Field(default=False, description="Flag for self-transfer/CC bill payment")
    confidence: float = Field(ge=0.0, le=1.0, description="Classification confidence score")

class RecurringCommitment(BaseModel):
    merchant: str
    category: CategoryEnum
    cadence: str = Field(description="Monthly, Quarterly, Annual")
    typical_amount: float
    monthly_equivalent: float
    occurrences_count: int
    last_seen_date: date
    is_mandate: bool

class FinancialMetricsSummary(BaseModel):
    statement_start: date
    statement_end: date
    total_income: float
    total_spend: float
    net_savings: float
    savings_rate_pct: float
    fixed_commitments_total: float
    fixed_obligation_ratio_pct: float
    category_breakdown: dict[CategoryEnum, float]
    top_merchants: list[tuple[str, float]]
    largest_single_debit: NormalizedTransaction

class GroundedInsight(BaseModel):
    id: str
    headline: str
    narrative: str
    category_focus: Optional[CategoryEnum] = None
    supporting_amount: float
    grounded_verified: bool = True
```

---

## 6. Privacy, Security & PII Protection Architecture

### 6.1 PII Masking & Redaction Pipeline

Before any narration or payload is processed by cloud services (or displayed in shareable reports), it passes through the **Redaction Engine**:

```mermaid
flowchart LR
    RawText["UPI/DR/9876543210@paytm/RAMESH SHARMA/HDFC000123/Payment"]
    
    subgraph Redactor ["Deterministic Sanitizer"]
        direction TB
        R1["Phone & VPA Masker:\n9876543210@paytm -> [MASKED_UPI]"]
        R2["Account & Card PAN Masker:\n4521XXXXXX1234 -> [MASKED_CARD]"]
        R3["IFSC & Bank Branch Stripper:\nHDFC000123 -> [BANK_REF]"]
        R4["PII Name Entity Redaction:\nRAMESH SHARMA -> [PERSON]"]
    end

    SanitizedText["UPI/DR/[MASKED_UPI]/[PERSON]/[BANK_REF]/Payment"]

    RawText --> Redactor --> SanitizedText
```

#### Masking Rules Table
| Sensitive Field | Detection Mechanism | Redacted Representation |
|:---|:---|:---|
| **Primary Account Number (PAN) / Debit Card** | Regex: `\b(?:\d[ -]*?){13,16}\b` | `XXXX-XXXX-XXXX-[LAST4]` |
| **Phone Number / Mobile** | Regex: `(?:\+91[\-\s]?)?[6-9]\d{9}` | `[PHONE_REDACTED]` |
| **UPI ID / VPA** | Regex: `[\w\.\-]+@(okhdfcbank|okaxis|paytm|ybl|ibl|upi)` | `[VPA_USER]@\1` |
| **Account Number** | Regex: `\b\d{9,18}\b` (when labeled A/C or Acct) | `[A/C_REDACTED]` |
| **P2P Beneficiary Name** | NER / Heuristic lookup against Indian Common Names | `[INDIVIDUAL_NAME]` |

### 6.2 Zero-Retention Data Lifecycle

```
[User Browser]
      │ (HTTPS POST Multipart)
      ▼
[In-Memory Buffer] ──> [Cleaning & Math Engine] ──> [Analytics State]
      │                                                     │
      ├── (Never written to persistent disk/SSD)            │
      └── (Destroyed immediately on session end / refresh)   ▼
                                                    [Export / UI Display]
```

1. **Ephemeral Execution:** Statement bytes are held in memory (`io.BytesIO`) during parsing and discarded immediately after memory structures are formed.
2. **No Data-at-Rest:** No SQL databases or local file caches store raw transaction text unless explicitly opted-in by the user for local-only bookmarking.
3. **Disclaimers:** UI explicitly renders legal notices:
   > *"RupeeRadar provides informational analysis and automated categorization for personal insights. It does not constitute financial, investment, legal, or tax advice."*

---

## 7. Technology Stack & Architectural Decision Records (ADRs)

### Technology Stack Matrix

| Domain | Technology Choice | Rationale |
|:---|:---|:---|
| **Core Runtime** | Python 3.11+ | Optimal ecosystem for data wrangling, typing, and local ML. |
| **Data Engine** | Pandas / Polars + NumPy | Vectorized performance for tabular operations and multi-column aggregations. |
| **Data Validation** | Pydantic v2 | High-speed Rust-based schema validation and serialization. |
| **PDF Extraction** | `pdfplumber` + `pypdf` | Superior bounding-box table reconstruction for complex bank statements. |
| **String & Fuzzy Matching** | `rapidfuzz` | C++ backed Levenshtein and token-sort metrics for high-speed merchant matching. |
| **AI / NLP Fallback** | Gemini API (via `google-genai`) | Low-latency, cost-effective structured JSON generation for zero-PII classifications. |
| **Frontend Dashboard** | Streamlit (or React + FastAPI) | Instant interactive dashboarding, rapid prototyping, built-in file upload state. |
| **Export Engine** | `WeasyPrint` / HTML-to-PDF | Production-grade CSS-paged PDF generation with masked data views. |

---

### Architectural Decision Records

#### ADR-1: Deterministic Arithmetic over AI Calculations
- **Context:** LLMs suffer from numerical instability, token truncation, and hallucination when performing multi-row math on bank statements.
- **Decision:** Mandate that 100% of arithmetic, sums, percentages, and metrics be performed in deterministic Python code. The LLM receives pre-calculated numbers only.
- **Consequences:** Completely eliminates calculation hallucinations; ensures financial auditability.

#### ADR-2: Multi-Tier Cascading Categorization
- **Context:** Relying solely on LLMs for categorizing every single row of a 500-transaction statement is slow, costly, and leaks data unnecessarily. Pure regex rules fail on novel merchants.
- **Decision:** Implement a 4-tier cascade: Regex Rules $\to$ Merchant Knowledge Graph $\to$ Local Embeddings $\to$ LLM Fallback for ambiguous narrations.
- **Consequences:** >85% of transactions resolve locally in microseconds at zero API cost; only ambiguous tail transactions invoke the external fallback.

#### ADR-3: Client-Side / In-Memory Session Storage
- **Context:** Storing raw financial statements in persistent cloud databases presents security liabilities under data protection regulations (e.g., India's DPDP Act).
- **Decision:** Adopt an ephemeral in-memory session model. When the user closes the tab or triggers "Clear Data", all data structures are purged from memory.
- **Consequences:** Substantially reduced compliance overhead; maximal user trust.

---

## 8. Edge Case Handling & Financial Domain Logic

```mermaid
flowchart TD
    EdgeCase{"Edge Case Detected"}
    
    EdgeCase -->|"Merchant Refund / Reversal"| EC1["Offset matching spend category;\nDo NOT treat as Salary or Income"]
    EdgeCase -->|"Credit Card Bill Payment"| EC2["Flag as 'Internal Transfer';\nAvoid double-counting with card txns"]
    EdgeCase -->|"Self-Transfer (Own A/C)"| EC3["Exclude from Income and Spend totals"]
    EdgeCase -->|"P2P Personal UPI"| EC4["Assign to 'Other (Personal Transfer)';\nFlag for user review"]
    EdgeCase -->|"Split Salary Credits / Bonus"| EC5["Aggregate into Monthly Income;\nAnnotate irregularity in insights"]
    EdgeCase -->|"Non-INR Foreign Currency"| EC6["Convert via transaction FX rate\nor flag as Multi-Currency Line"]
```

1. **Reversals and Refunds:**  
   When a credit arrives from a retail merchant (e.g., `SWIGGY_REFUND` or `AMAZON RET`), treating it as income distorts savings metrics. The engine maps it as a negative spend in `Food` or `Shopping`, reducing the category expense total.
2. **Credit Card Bill Payments:**  
   Payments toward credit cards (`CRED`, `HDFC CC PYMT`) are marked as `is_internal_transfer = True` so they do not artificially double-count expenditures when both bank and card statements are uploaded.
3. **P2P UPI Ambiguity:**  
   Transfers between individuals (e.g., `UPI/DR/12345/RAHUL/dinner split`) are assigned to `Other` with a secondary tag `Personal Transfer`, allowing the user to reclassify with a single click.
4. **Single-Month Statements:**  
   If statement history is $<45$ days, time-series clustering for recurring detection cannot establish periodicity. The engine dynamically pivots to keyword heuristics (`NACH`, `EMI`, `SIP`, `SUBSCRIPTION`) and notifies the user.

---

## 9. User Experience & Presentation Layer

### Dashboard Architecture Wireframe

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 🪙 RupeeRadar ── AI Personal Finance Intelligence          [ Upload New ↺ ] │
├─────────────────────────────────────────────────────────────────────────────┤
│ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────────────┐ │
│ │ Total Income │ │ Total Spend  │ │ Net Savings  │ │ Savings Rate         │ │
│ │  ₹1,25,000   │ │   ₹68,450    │ │   ₹56,550    │ │  45.2%   [● Healthy]   │ │
│ └──────────────┘ └──────────────┘ └──────────────┘ └──────────────────────┘ │
├───────────────────────────────────────┬─────────────────────────────────────┤
│ 📊 Spending by Category (Interactive) │ 💡 AI-Grounded Executive Insights   │
│ ┌───────────────────────────────────┐ │ ┌─────────────────────────────────┐ │
│ │      [Donut / Bar Chart]          │ │ │ • Food represents 27% (₹18,450) │ │
│ │ Food: 27%     EMI: 22%            │ │ │   with ₹9,200 spent on Swiggy   │ │
│ │ Rent: 25%     Shopping: 12%       │ │ │ • 5 Subscriptions detected     │ │
│ │ Bills: 8%     Other: 6%           │ │ │   costing ₹2,847/month          │ │
│ └───────────────────────────────────┘ │ │ • Fixed commitments total 48%   │ │
├───────────────────────────────────────┴─┴─────────────────────────────────┤
│ 🔄 Recurring Commitments & Mandates (EMIs, Subscriptions, Rent, SIPs)       │
│ ┌────────────┬──────────────┬────────────┬─────────────┬────────────────┐ │
│ │ Merchant   │ Category     │ Cadence    │ Amount      │ Annual Cost    │ │
│ ├────────────┼──────────────┼────────────┼─────────────┼────────────────┤ │
│ │ HDFC Home  │ EMI          │ Monthly    │ ₹25,000     │ ₹3,00,000      │ │
│ │ Netflix    │ Subscription │ Monthly    │ ₹649        │ ₹7,788         │ │
│ └────────────┴──────────────┴────────────┴─────────────┴────────────────┘ │
├─────────────────────────────────────────────────────────────────────────────┤
│ 📋 Cleaned Transactions Explorer [Search...] [Filter Category ▼] [Export ⬇] │
│ ┌────────────┬─────────────┬───────────┬──────────────┬────────┬──────────┐ │
│ │ Date       │ Merchant    │ Category  │ Channel      │ Amount │ Actions  │ │
│ ├────────────┼─────────────┼───────────┼──────────────┼────────┼──────────┤ │
│ │ 2026-10-14 │ Swiggy      │ Food      │ UPI          │ ₹450   │ [Edit ✎] │
│ └────────────┴─────────────┴───────────┴──────────────┴────────┴──────────┘ │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Key UI Features
- **Instant Category Correction:** Users can edit any row's category; edits feed into the local session memory and instantly recalculate all financial metrics.
- **Privacy Mode Toggle:** A single click masks all merchant names, account numbers, and exact rupee values with blurred privacy overlays, allowing safe screen sharing or report exporting.

---

## 10. Deployment & Operational Architecture

```mermaid
flowchart TD
    subgraph DeploymentModes ["Deployment Configurations"]
        direction TB
        
        subgraph LocalMode ["Mode A: Local Standalone (Developer / Privacy-Max)"]
            LocalPy["Python VirtualEnv / Desktop Docker"]
            LocalStreamlit["Streamlit Engine (Port 8501)"]
            LocalPy --- LocalStreamlit
        end
        
        subgraph CloudMode ["Mode B: Cloud Containerized (Multi-User)"]
            WebLB["HTTPS / Reverse Proxy (Caddy / Nginx)"]
            AppContainer["Stateless App Container\n(FastAPI + Uvicorn)"]
            ClientSPA["Static React / SPA CDN"]
            
            WebLB --> ClientSPA
            WebLB --> AppContainer
        end
    end
```

### Operational Best Practices
1. **Containerization:** Docker container with non-root user execution, memory limits (512MB default), and read-only root filesystems where applicable.
2. **Ephemeral Scratch Space:** Temporary uploaded statement streams are cleared with `tempfile.SpooledTemporaryFile(max_size=10MB)` to prevent lingering disk artifacts.
3. **Observability:** Structured logging (`structlog`) strips all transaction text, logging only operational metrics (e.g., `rows_processed: 482, latency_ms: 184, confidence_avg: 0.94`).

---

## 11. Extensibility & Stretch Roadmap

1. **Natural Language Financial Q&A (Conversational Copilot):**
   - Provide a chat interface allowing queries such as *"How much did I spend on Swiggy and Zomato combined in October?"*
   - Implementation: Text-to-SQL or Pandas query generation over pre-sanitized in-memory DataFrames, preserving strict numerical determinism.
2. **Anomaly & Spike Detection:**
   - Statistical z-score alerts for unexpected bill hikes (e.g., electricity bill increased by 65% compared to the 3-month median).
3. **Forgotten Subscription Hunter:**
   - Detects low-usage recurring debits where inter-transaction frequency is regular, estimating total annual drain.
4. **Account Aggregator (AA) Integration Readiness:**
   - Decoupled ingestion layer allows seamless drop-in replacement of file parsers with the RBI Account Aggregator FIU (Financial Information User) JSON schema.

---

*Document Author: RupeeRadar Core Systems Architecture Team*  
*Last Reviewed: November 2026*
