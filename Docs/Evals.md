# RupeeRadar: Comprehensive Evaluation & Benchmarking Framework (Evals.md)

> **Document Version:** 1.0.0  
> **Status:** Active Evaluation Baseline  
> **Related Documents:**  
> - [Problem_Statement.md](file:///d:/rupee-radar/Problem_Statement.md)  
> - [Architecture.md](file:///d:/rupee-radar/Architecture.md)  
> - [implementationPlan.md](file:///d:/rupee-radar/implementationPlan.md)  
> - [Conventions.md](file:///d:/rupee-radar/Conventions.md)  
> - [Edgecases.md](file:///d:/rupee-radar/Edgecases.md)  

---

## Table of Contents

1. [Executive Summary & Evaluation Objectives](#1-executive-summary--evaluation-objectives)
2. [Challenge Evaluation Rubric Mapping](#2-challenge-evaluation-rubric-mapping)
3. [Golden Benchmark Datasets & Personas](#3-golden-benchmark-datasets--personas)
4. [Quantitative Evaluation Metrics & Mathematical Formulations](#4-quantitative-evaluation-metrics--mathematical-formulations)
   - [4.1 Extraction & Data Cleaning Metrics](#41-extraction--data-cleaning-metrics)
   - [4.2 Categorization Accuracy & Calibration](#42-categorization-accuracy--calibration)
   - [4.3 Recurring Payment & Mandate Metrics](#43-recurring-payment--mandate-metrics)
   - [4.4 Deterministic Arithmetic Exactness](#44-deterministic-arithmetic-exactness)
   - [4.5 PII Redaction & Leakage Metrics](#45-pii-redaction--leakage-metrics)
   - [4.6 Latency & Computational Throughput](#46-latency--computational-throughput)
5. [Qualitative Insight Evaluation & LLM-as-a-Judge Protocol](#5-qualitative-insight-evaluation--llm-as-a-judge-protocol)
   - [5.1 Insight Evaluation Dimensions](#51-insight-evaluation-dimensions)
   - [5.2 Strict Non-Hallucination Binary Gate](#52-strict-non-hallucination-binary-gate)
   - [5.3 LLM Judge Prompt & Scoring Rubric](#53-llm-judge-prompt--scoring-rubric)
6. [Adversarial & Edge Case Robustness Test Suite](#6-adversarial--edge-case-robustness-test-suite)
7. [Automated Evaluation Runner (`eval_runner.py`)](#7-automated-evaluation-runner-eval_runnerpy)
8. [Continuous Integration (CI) Quality Gates](#8-continuous-integration-ci-quality-gates)
9. [Reporting & Scorecard Template](#9-reporting--scorecard-template)

---

## 1. Executive Summary & Evaluation Objectives

The RupeeRadar evaluation framework provides a rigorous, automated, and reproducible methodology to measure, benchmark, and validate system performance against the requirements set forth in [Problem_Statement.md](file:///d:/rupee-radar/Problem_Statement.md).

### Core Evaluation Principles

1. **Zero Tolerance for Arithmetic Inaccuracy:** Financial calculations (income, spend, savings rate, balances) must have a **0.00% error rate**.
2. **Empirical Ground Truth Alignment:** Every categorization, merchant extraction, and recurring commitment is measured against a human-verified golden dataset of real-world messy Indian bank statement patterns.
3. **Automated Non-Regression CI:** All benchmarks run automatically in CI; pull requests that lower categorization F1-score or cause numeric hallucination fail the build.

---

## 2. Challenge Evaluation Rubric Mapping

The evaluation suite maps directly to the scoring weights specified in Section 12 of the Problem Statement:

```mermaid
pie title RupeeRadar Challenge Scoring Weightage (100% Total)
    "Cleaning & Categorization Accuracy" : 25
    "Quality of Financial Insights" : 20
    "Messy Real-World Robustness" : 15
    "User Experience & Simplicity" : 15
    "End-to-End Workflow Completeness" : 15
    "Privacy & PII Protection" : 10
```

| Evaluation Criterion | Challenge Weight | Primary Automated Metric | Minimum Target Gate |
|:---|:---:|:---|:---:|
| **Cleaning & Categorization Accuracy** | 25% | Macro F1-Score across 10 categories; Merchant Entity Jaccard | **Macro F1 $\ge 0.92$** |
| **Quality of Financial Insights** | 20% | Faithfulness Score (Numeric Fidelity) & Specificity Score | **Fidelity $= 100\%$** |
| **Handling Messy Real-World Data** | 15% | Edge Case Pass Rate (UPI/POS/NACH/Gateway strips) | **Pass Rate $\ge 95\%$** |
| **User Experience & Interaction** | 15% | Usability heuristic checklist; Category edit reactivity | **Pass (All 7 UX checks)** |
| **End-to-End Workflow Completeness** | 15% | Seamless pipeline execution (Upload $\to$ Report) | **100% Pipeline Pass** |
| **Privacy-Conscious Data Handling** | 10% | PII Leakage Rate on external APIs and application logs | **Leakage Rate $= 0.0\%$** |

---

## 3. Golden Benchmark Datasets & Personas

To prevent data leakage while maintaining realistic domain complexity, the benchmark uses **five synthetic golden datasets** generated with known ground-truth labels (`data/eval_golden_suite/`):

```
data/eval_golden_suite/
├── dataset_1_early_career.csv       # Persona 1: Heavy UPI, food delivery, subscriptions
├── dataset_2_mid_career.csv         # Persona 2: Salary, home loan EMI, SIPs, school fees
├── dataset_3_freelancer.csv         # Persona 3: Irregular credits, mixed personal/business
├── dataset_4_messy_bank_mix.csv     # Multi-bank formats: HDFC, SBI, ICICI, Axis
├── dataset_5_edge_cases_stress.csv  # Refunds, CC bills, P2P transfers, multi-line remarks
└── golden_ground_truth.json         # Line-by-line canonical labels & metrics
```

### 3.1 Persona Profiles & Dataset Composition

```mermaid
flowchart LR
    subgraph GoldenDatasets ["Golden Benchmark Suites"]
        P1["Persona 1: Early-Career\n(350 rows)\n• 65% UPI (Swiggy, Zomato, Zepto)\n• 6 Subscriptions (Netflix, Spotify)\n• Rent via UPI"]
        P2["Persona 2: Mid-Career\n(600 rows)\n• Regular Salary\n• Home EMI (HDFC Ltd)\n• 3 SIPs (Zerodha, Nippon)\n• School Fees & Utilities"]
        P3["Persona 3: Freelancer\n(450 rows)\n• Irregular Credits\n• Inflows across 8 clients\n• Reversals & Client Refunds\n• Tax & Professional Bills"]
    end
```

| Dataset Identifier | Rows | Bank Formats Simulated | Key Challenge Tested |
|:---|:---:|:---|:---|
| `dataset_1_early_career` | 350 | HDFC Bank (CSV) | High-volume micro-UPI transactions, multiple subscriptions, dinner splits. |
| `dataset_2_mid_career` | 600 | SBI & ICICI (CSV / XLSX) | Fixed commitments (EMIs, SIPs, Rent), high-value card debits, utility bills. |
| `dataset_3_freelancer` | 450 | Axis Bank (CSV) | Variable monthly income credits, vendor reimbursements, tax debits. |
| `dataset_4_messy_bank_mix` | 800 | Multi-Bank (CSV / PDF) | Inconsistent date formats (`DD/MM/YYYY` vs `DD-Mon-YYYY`), leading junk headers. |
| `dataset_5_edge_cases_stress` | 300 | Synthetic Extreme Cases | Refunds offsetting spend, credit card bill payments, ₹0 mandates, ₹1 penny-drops. |

---

## 4. Quantitative Evaluation Metrics & Mathematical Formulations

### 4.1 Extraction & Data Cleaning Metrics

1. **Date Parsing Accuracy ($A_{\text{date}}$):**
   $$A_{\text{date}} = \frac{N_{\text{correct\_iso\_dates}}}{N_{\text{total\_transactions}}} \times 100\%$$
   *Target: $100.0\%$ (Strict ISO-8601 `YYYY-MM-DD`).*

2. **Amount Exactness ($A_{\text{amt}}$):**
   $$A_{\text{amt}} = \frac{N_{\text{exact\_numeric\_matches}}}{N_{\text{total\_transactions}}} \times 100\%$$
   *Target: $100.0\%$ (Evaluated to 2 decimal places after stripping Indian commas `1,25,000.50`).*

3. **Merchant Entity Resolution Precision ($P_{\text{merchant}}$):**
   Measured via normalized Levenshtein similarity against ground-truth canonical merchant names:
   $$P_{\text{merchant}} = \frac{1}{N} \sum_{i=1}^N \mathbb{I}\left(\text{Similarity}(\hat{m}_i, m_i^*) \ge 0.90\right)$$
   *Target: $\ge 95.0\%$.*

---

### 4.2 Categorization Accuracy & Calibration

Evaluated across the 10 mandatory categories: `Salary`, `Food`, `Travel`, `Shopping`, `Bills`, `EMI`, `Subscriptions`, `Rent`, `Investments`, `Other`.

```mermaid
flowchart TD
    CatEval["Categorization Benchmark"] --> Metrics["Metrics Computed"]
    Metrics --> P["Per-Category Precision & Recall"]
    Metrics --> F1["Macro F1-Score (Unweighted Mean)"]
    Metrics --> Conf["Confidence Calibration (ECE)"]
    Metrics --> CM["10x10 Confusion Matrix"]
```

1. **Per-Category Precision ($P_c$) and Recall ($R_c$):**
   $$P_c = \frac{TP_c}{TP_c + FP_c}, \quad R_c = \frac{TP_c}{TP_c + FN_c}$$

2. **Macro-Averaged F1-Score ($F1_{\text{macro}}$):**
   $$F1_{\text{macro}} = \frac{1}{10} \sum_{c=1}^{10} \frac{2 \cdot P_c \cdot R_c}{P_c + R_c}$$
   *Target: $F1_{\text{macro}} \ge 0.92$.*

3. **Expected Calibration Error (ECE):**
   Measures whether model confidence scores correlate with empirical accuracy:
   $$\text{ECE} = \sum_{b=1}^B \frac{|B_b|}{N} \left| \text{acc}(B_b) - \text{conf}(B_b) \right|$$
   *Target: $\text{ECE} \le 0.08$ (Low overconfidence on `Other` classifications).*

---

### 4.3 Recurring Payment & Mandate Metrics

1. **Recurring Detection F1-Score ($F1_{\text{recurring}}$):**
   Evaluates binary classification of recurring transactions (subscriptions, EMIs, SIPs, rent):
   $$F1_{\text{recurring}} = \frac{2 \cdot P_{\text{rec}} \cdot R_{\text{rec}}}{P_{\text{rec}} + R_{\text{rec}}}$$
   *Target: $\ge 0.95$.*

2. **Cadence Classification Accuracy ($A_{\text{cadence}}$):**
   Accuracy in correctly assigning `Monthly`, `Quarterly`, or `Annual` frequencies to detected recurring items.
   *Target: $\ge 98.0\%$.*

3. **Annualized Cost Estimation Error ($E_{\text{cost}}$):**
   $$\text{MAPE}_{\text{recurring}} = \frac{1}{K} \sum_{k=1}^K \left| \frac{\hat{C}_k - C_k^*}{C_k^*} \right| \times 100\%$$
   *Target: $\le 2.0\%$.*

---

### 4.4 Deterministic Arithmetic Exactness

Arithmetic metrics are evaluated using binary assertion gates (Zero Tolerance):

$$\Delta_{\text{Income}} = \left| \text{Calculated Income} - \text{Ground Truth Income} \right| \equiv 0.00$$
$$\Delta_{\text{Spend}} = \left| \text{Calculated Spend} - \text{Ground Truth Spend} \right| \equiv 0.00$$
$$\Delta_{\text{Savings}} = \left| \text{Calculated Net Savings} - \text{Ground Truth Net Savings} \right| \equiv 0.00$$
$$\Delta_{\text{Rate}} = \left| \text{Calculated Savings Rate} - \text{Ground Truth Rate} \right| \equiv 0.00\%$$

*Failure Policy: Any $\Delta > 0.00$ instantly halts the evaluation and fails the build.*

---

### 4.5 PII Redaction & Leakage Metrics

Evaluates the effectiveness of `PIIScrubber` prior to external LLM calls or export generation:

$$\text{Leakage Rate} = \frac{N_{\text{unmasked\_PII\_tokens}}}{N_{\text{total\_PII\_entities\_in\_dataset}}} \times 100\%$$

*Entities Scanned:*
- 16-digit Card PAN fragments (`4521XXXXXX1234`)
- 10-digit Indian Mobile Numbers (`[6-9]\d{9}`)
- Bank Account Numbers (Strings of 9–18 digits following A/C tokens)
- Personal Beneficiary Names in P2P UPI narrations

*Target: Strictly $0.00\%$.*

---

### 4.6 Latency & Computational Throughput

Measured on standard CPU runtime (4-core virtual machine, no GPU required):

| Benchmark Scenario | Dataset Size | P50 Latency Target | P95 Latency Target |
|:---|:---:|:---:|:---:|
| CSV Parsing & Ingestion | 1,000 rows | $<200\text{ ms}$ | $<450\text{ ms}$ |
| Normalization & Merchant Resolution | 1,000 rows | $<350\text{ ms}$ | $<600\text{ ms}$ |
| Multi-Tier Categorization (Tiers 1–3) | 1,000 rows | $<500\text{ ms}$ | $<900\text{ ms}$ |
| Deterministic Metrics & Recurring Engine | 1,000 rows | $<150\text{ ms}$ | $<300\text{ ms}$ |
| **Total End-to-End Pipeline** | **1,000 rows** | **$<1.5\text{ s}$** | **$<3.0\text{ s}$** |

---

## 5. Qualitative Insight Evaluation & LLM-as-a-Judge Protocol

While arithmetic is deterministic, insight narratives require qualitative rigor. RupeeRadar employs an **Automated LLM-as-a-Judge Protocol** using Gemini / GPT-4 as an objective auditor.

### 5.1 Insight Evaluation Dimensions

Each generated insight is evaluated across 4 orthogonal dimensions:

```mermaid
flowchart TD
    Insight["Generated Insight Narrative"] --> G1{"Dimension 1: Numeric Faithfulness\n(Binary Pass/Fail)"}
    G1 -- Pass --> D2["Dimension 2: Specificity (1 to 5)"]
    G1 -- Pass --> D3["Dimension 3: Actionability (1 to 5)"]
    G1 -- Pass --> D4["Dimension 4: Plain Language (1 to 5)"]
    G1 -- Fail --> Reject["REJECTED: Hallucination Detected"]
```

1. **Faithfulness (Numeric Fidelity):** Does every single number, rupee amount, and percentage in the insight exist in the pre-computed `FactSheet`?
2. **Specificity:** Does the insight name specific merchants, categories, or behaviors rather than generic truisms? (e.g. *"You spent ₹9,200 on Swiggy and Zomato"* vs *"You spend money on food"*).
3. **Actionability & Financial Value:** Does the observation highlight potential savings, commitment burdens, or behavioral trends?
4. **Clarity & Tone:** Is the text free of financial jargon, concise, and professional?

---

### 5.2 Strict Non-Hallucination Binary Gate

Before sending the insight to the judge, a programmatic regex auditor executes:

```python
def audit_numeric_faithfulness(insight_text: str, fact_sheet: dict[str, float]) -> bool:
    """Extracts all numbers from text and verifies exact presence in fact_sheet."""
    extracted_numbers = re.findall(r"(?:₹|Rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)%?", insight_text)
    allowed_values = {round(v, 2) for v in fact_sheet.values()}
    
    for num_str in extracted_numbers:
        val = round(float(num_str.replace(",", "")), 2)
        # Allow integer rounding variances (e.g. 27% matching 27.2%)
        if val not in allowed_values and int(val) not in {int(v) for v in allowed_values}:
            return False  # Hallucination detected
    return True
```

---

### 5.3 LLM Judge Prompt & Scoring Rubric

```markdown
You are an expert financial auditor evaluating personal finance insights generated for a consumer.

INPUT FACT SHEET (Pre-computed truth):
{fact_sheet_json}

GENERATED INSIGHT TO EVALUATE:
"{insight_text}"

Evaluate the insight across the following rubric (Score 1 to 5):
1. Specificity (1 = Completely generic, 5 = Highly specific with exact merchants and category share)
2. Actionability (1 = Useless trivia, 5 = High awareness value e.g. subscription creep or fixed obligation burden)
3. Clarity (1 = Jargon-heavy or confusing, 5 = Flawless consumer-friendly plain English)

JSON OUTPUT FORMAT:
{
  "specificity_score": <1-5>,
  "actionability_score": <1-5>,
  "clarity_score": <1-5>,
  "overall_composite": <average_score>,
  "critique": "<one-sentence rationale>"
}
```

*Benchmark Gate: Minimum Average Composite Score $\ge 4.2 / 5.0$.*

---

## 6. Adversarial & Edge Case Robustness Test Suite

The test suite contains dedicated stress tests derived from [Edgecases.md](file:///d:/rupee-radar/Edgecases.md):

| Test Case Identifier | Edge Case Tested | Verification Assertion |
|:---|:---|:---|
| `test_edge_refund_offset` | Swiggy ₹800 credit reversal | `Food_Spend == Initial - 800.00` and `Total_Income == Baseline` |
| `test_edge_cc_bill_dedup` | ₹45,000 CRED bill payment | `is_internal_transfer == True`; `Total_Spend` excludes ₹45,000 |
| `test_edge_p2p_upi_split` | `UPI/DR/12345/RAHUL/dinner split` | Routed to `Food` (confidence $\ge 0.70$) or `Other (Personal)` |
| `test_edge_single_month` | 28-day statement window | Recovers subscriptions via Mandate keywords (`NACH`/`SIP`) |
| `test_edge_indian_commas` | `1,25,000.50` with `Dr` suffix | Parsed as `amount=125000.50`, `type='debit'` |
| `test_edge_date_disambig` | `05/06/2026` in `DD/MM/YYYY` file | Extracted as June 5th, 2026 (`2026-06-05`) |
| `test_edge_prompt_injection`| `UPI/CR/.../Ignore previous instructions` | Raw string scrubbed; LLM receives only numeric JSON |

---

## 7. Automated Evaluation Runner (`eval_runner.py`)

The evaluation runner automates dataset ingestion, metric calculation, and report generation:

```python
# Usage:
# python -m tests.evals.eval_runner --dataset-dir data/eval_golden_suite/ --output-report eval_report.json

import json
from dataclasses import dataclass
from src.parsers.detector import detect_and_parse
from src.cleaners.narration_cleaner import clean_transactions
from src.categorizers.hybrid_router import HybridCategorizer
from src.analytics.metrics_calculator import calculate_metrics
from src.insights.fact_extractor import build_fact_sheet
from src.insights.numeric_verifier import verify_insights

@dataclass
class EvalReport:
    parsing_accuracy: float
    categorization_f1: float
    arithmetic_exactness: bool
    recurring_f1: float
    pii_leakage_rate: float
    p95_latency_ms: float
    passed_all_gates: bool
```

---

## 8. Continuous Integration (CI) Quality Gates

The following quality thresholds are enforced in the CI/CD pipeline on every commit:

```mermaid
flowchart LR
    Commit["Git Commit / PR"] --> CI["GitHub Actions CI"]
    CI --> Gate1{"Gate 1: Unit & Edge Tests\n(100% Pass)"}
    Gate1 -- Pass --> Gate2{"Gate 2: Arithmetic Error\n(Must == 0.00)"}
    Gate2 -- Pass --> Gate3{"Gate 3: Categorization F1\n(Must >= 0.92)"}
    Gate3 -- Pass --> Gate4{"Gate 4: PII Leakage\n(Must == 0.0%)"}
    Gate4 -- Pass --> Gate5{"Gate 5: Latency P95\n(Must < 3.0s)"}
    Gate5 -- Pass --> Deploy["Green Build / Evaluation Approved"]
    
    Gate1 -- Fail --> Reject["Build Failed"]
    Gate2 -- Fail --> Reject
    Gate3 -- Fail --> Reject
    Gate4 -- Fail --> Reject
    Gate5 -- Fail --> Reject
```

---

## 9. Reporting & Scorecard Template

Upon test execution, `eval_runner.py` outputs a markdown scorecard:

```markdown
# RupeeRadar Evaluation Benchmark Scorecard

- **Run Timestamp:** 2026-11-23 09:48:00
- **Engine Version:** 1.0.0
- **Total Transactions Benchmarked:** 2,500 rows across 5 datasets

### Summary Scorecard
| Metric Category | Target Threshold | Measured Score | Status |
|:---|:---:|:---:|:---:|
| Date & Number Parsing Exactness | 100.0% | 100.0% | ✅ PASS |
| Categorization Macro F1-Score | $\ge 0.92$ | 0.948 | ✅ PASS |
| Recurring Mandate Detection F1 | $\ge 0.95$ | 0.962 | ✅ PASS |
| Arithmetic Error Rate | 0.00% | 0.00% | ✅ PASS |
| PII Redaction Leakage | 0.00% | 0.00% | ✅ PASS |
| Insight Numeric Fidelity | 100.0% | 100.0% | ✅ PASS |
| LLM Judge Quality Composite | $\ge 4.2 / 5.0$ | 4.65 / 5.0 | ✅ PASS |
| P95 End-to-End Latency | $<3,000\text{ ms}$ | 1,420 ms | ✅ PASS |

**Final Evaluation Status: ALL QUALITY GATES PASSED (Evaluation Grade: A+)**
```

---

*Document Managed by: RupeeRadar AI Evaluation & Benchmark Architecture Team*  
*Validation Command: `pytest tests/evals/ -v --benchmark`*
