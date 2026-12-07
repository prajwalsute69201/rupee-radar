# RupeeRadar: AI Challenge Problem Statement

> **One-line summary:** Build an AI-powered personal finance assistant that turns a raw, messy bank statement into a clear, shareable picture of where a user's money is going.

---

## Table of Contents

1. [Background](#1-background)
2. [Problem Definition](#2-problem-definition)
3. [Challenge](#3-challenge)
4. [Objectives](#4-objectives)
5. [Target Users and Personas](#5-target-users-and-personas)
6. [Core Requirements](#6-core-requirements)
7. [Detailed Functional Specification](#7-detailed-functional-specification)
8. [Input Data Specification](#8-input-data-specification)
9. [Expected Output and Deliverables](#9-expected-output-and-deliverables)
10. [Non-Functional Requirements](#10-non-functional-requirements)
11. [Privacy and Security Expectations](#11-privacy-and-security-expectations)
12. [Evaluation Criteria](#12-evaluation-criteria)
13. [Constraints and Scope](#13-constraints-and-scope)
14. [Suggested Approach (Non-Binding)](#14-suggested-approach-non-binding)
15. [Sample Messy Transaction Descriptions](#15-sample-messy-transaction-descriptions)
16. [Edge Cases to Consider](#16-edge-cases-to-consider)
17. [Stretch Goals](#17-stretch-goals)
18. [Submission Checklist](#18-submission-checklist)
19. [Glossary](#19-glossary)

---

## 1. Background

Working professionals in India routinely make **hundreds of transactions every month** across many channels:

- **UPI** payments (to merchants, friends, and family)
- **Debit and credit cards**
- **Bank transfers** (NEFT, IMPS, RTGS)
- **Subscriptions** (streaming, software, memberships)
- **EMIs** (home, vehicle, personal, and consumer-durable loans)
- **Rent and utilities**
- **Shopping, food delivery, and travel**
- **Investments** (SIPs, mutual funds, stocks, recurring deposits)

Bank statements contain all of this information, but they are hard to use as-is. Transaction descriptions are:

- **Messy**: e.g., `UPI/DR/403812345678/SWIGGY/okaxis/Payment` or `POS 4521XXXXXX1234 AMZN PAY IN`
- **Inconsistent**: the same merchant appears in many formats across banks, channels, and months
- **Truncated or coded**: bank-specific prefixes, reference numbers, and abbreviations hide the real merchant
- **Hard to categorize manually**: doing so for hundreds of rows each month is tedious, so most people never do it

As a result, people lack a clear view of their financial behavior, even though the raw data exists.

---

## 2. Problem Definition

> *Given raw bank statement data, automatically extract clean transactions, categorize them, detect recurring payments, compute key financial metrics, and communicate the results as clear, personalized, human-readable insights, while treating the user's sensitive financial data with care.*

The core difficulty is bridging the gap between **unstructured, noisy transaction text** and **structured, trustworthy financial understanding**.

---

## 3. Challenge

Build **RupeeRadar**, an AI-powered personal finance assistant that helps users understand where their money is going by analyzing their bank statement data.

The application should allow a user to:

1. **Upload** bank statement data
2. **Extract and clean** transactions into a structured format
3. **Categorize** expenses
4. **Detect** recurring payments
5. **Generate** spending insights
6. **View** the results in a simple dashboard or report

---

## 4. Objectives

Create an **end-to-end solution** that converts raw financial transaction data into meaningful personal finance insights.

The solution should help a user answer questions such as:

| # | Question the user wants answered |
|---|----------------------------------|
| 1 | What are my biggest spending categories? |
| 2 | How much did I spend this month? |
| 3 | Which transactions are recurring subscriptions or EMIs? |
| 4 | What was my biggest transaction? |
| 5 | What are the top insights from my spending behavior? |

Additional questions a strong solution may also answer:

- How much did I earn, spend, and save this month?
- How does this month compare to previous months?
- How much of my income goes to fixed commitments (rent, EMIs, subscriptions) versus discretionary spending?
- Are there subscriptions I may have forgotten about?

---

## 5. Target Users and Personas

**Primary user:** a salaried working professional with regular income and a mix of fixed and discretionary expenses.

| Persona | Profile | What they need |
|---------|---------|----------------|
| **Early-career professional** | 22–28 years old, first salary, heavy UPI and food-delivery use | Awareness of lifestyle spending and subscriptions |
| **Mid-career professional** | 28–40 years old, rent or home EMI, SIPs, insurance, family expenses | Visibility into fixed commitments, savings rate, and investments |
| **Freelancer or multi-income user** | Irregular income credits, mixed personal and business transactions | Clear income versus spend view despite irregular inflows |

**User expectations:** minimal effort (upload and go), plain-language results, no financial jargon, and confidence that their data is handled safely.

---

## 6. Core Requirements

The solution **must**:

1. **Accept** bank statement data as input.
2. **Extract or clean** transactions into a structured format.
3. **Categorize** transactions into meaningful groups: **Food, Travel, Shopping, Bills, EMI, Subscriptions, Salary, Rent, Investments, and Other.**
4. **Identify recurring transactions** such as subscriptions, EMIs, rent, SIPs, or insurance payments.
5. **Calculate key financial metrics:** total income, total spend, savings, top categories, and biggest transactions.
6. **Generate clear, human-readable spending insights** that use **actual transaction amounts**.
7. **Present the final output** through a simple user interface, dashboard, or downloadable report.

---

## 7. Detailed Functional Specification

### 7.1 Data Ingestion

- Accept at least one common input format (e.g., **CSV**; optionally **XLSX** or **text-based PDF**).
- Validate the upload: check file type and size, and detect missing or unreadable columns.
- Show a clear, friendly error message when the file cannot be parsed.
- Support at least one bank format well; handling multiple formats is a bonus.

### 7.2 Transaction Extraction and Cleaning

Convert raw rows into a structured schema. A recommended schema:

| Field | Description |
|-------|-------------|
| `date` | Normalized transaction date (ISO `YYYY-MM-DD`) |
| `raw_description` | Original narration, preserved for traceability |
| `clean_description` | Normalized description (noise and reference IDs removed) |
| `merchant` | Extracted or inferred merchant or payee name |
| `amount` | Absolute transaction amount (numeric) |
| `type` | `debit` or `credit` |
| `balance` | Running balance, if available |
| `channel` | UPI / Card / NEFT / IMPS / ATM / Auto-debit / Other |
| `category` | Assigned category |
| `is_recurring` | Boolean flag for recurring payments |
| `confidence` | Confidence score for the category assignment |

Cleaning tasks include:

- Normalizing date formats and number formats (including Indian digit grouping such as `1,25,000.00`)
- Handling separate debit and credit columns, or a single signed amount column
- Removing duplicates and handling reversals and refunds sensibly
- Stripping reference numbers, UPI handles, card fragments, and bank-specific prefixes
- Standardizing merchant names (e.g., `SWIGGY`, `Swiggy Limited`, and `SWIGGY*ORDER` map to **Swiggy**)

### 7.3 Categorization

- Assign each transaction to one of the required categories: **Food, Travel, Shopping, Bills, EMI, Subscriptions, Salary, Rent, Investments, Other**.
- Handle messy and unseen descriptions gracefully, falling back to **Other** rather than guessing wildly.
- Use any suitable approach: rules and keyword matching, a merchant dictionary, ML or LLM-based classification, or a hybrid.
- Provide a way to see (and, ideally, correct) the category assigned to a transaction.
- Differentiate **credits** (Salary, refunds, interest, transfers in) from **debits**.

### 7.4 Recurring Payment Detection

Identify payments that repeat, such as **subscriptions, EMIs, rent, SIPs, and insurance premiums**.

Signals a solution may use:

- Same or similar merchant appearing across multiple months
- Same or near-same amount (allowing small variance)
- Regular interval (roughly monthly, quarterly, or annual)
- Keywords such as `EMI`, `SIP`, `NACH`, `ECS`, `AUTOPAY`, `MANDATE`, `PREMIUM`

For each recurring item, show: merchant, typical amount, frequency, last seen date, and the estimated monthly or annual cost.

### 7.5 Financial Metrics

Calculate at minimum:

- **Total income** (credits classified as income)
- **Total spend** (debits, excluding investments and internal transfers where appropriate)
- **Net savings** (income minus spend) and **savings rate** (%)
- **Top spending categories** (amount and share of total)
- **Biggest transactions** (top N debits, and the single largest)
- **Monthly totals** and, where data allows, month-over-month change
- **Recurring commitments total** (monthly fixed obligations)

### 7.6 Insight Generation

Generate **at least three personalized insights**, written in clear, human-readable language, **grounded in actual transaction amounts**. Insights should be specific, not generic.

**Good insight examples:**

- "You spent **₹18,450 on Food** this month, 27% of your total spend. **₹9,200** of it went to Swiggy and Zomato."
- "You have **6 active subscriptions** costing **₹2,847 per month** (about **₹34,164 per year**). Netflix and an unused gym membership account for ₹1,498."
- "Your fixed commitments (rent + EMI + SIP) total **₹52,000**, which is **58%** of your salary credit."
- "Your largest single expense was **₹45,000** to *XYZ Electronics* on 14 Oct."

**Poor insight examples (avoid):**

- "You should save more money." *(generic, no data)*
- "Food is a category." *(not an insight)*

Insights may be template-driven, LLM-generated, or hybrid. Any numbers quoted **must match the underlying data**.

### 7.7 Presentation Layer

Provide at least one of:

- An interactive **dashboard** (web app, Streamlit, notebook UI, etc.)
- A **downloadable report** (PDF, HTML, or similar)
- A **shareable visual summary**

Recommended dashboard elements:

- Summary cards: Income, Spend, Savings, Savings rate
- Category breakdown chart (pie, donut, or bar)
- Monthly spend trend
- Table of cleaned and categorized transactions (searchable and filterable)
- Recurring payments panel
- Top transactions list
- Insights panel

---

## 8. Input Data Specification

### 8.1 Expected Input

- Bank statement data as **CSV** (required to support), with optional XLSX or PDF support.
- Typical columns: `Date`, `Narration / Description`, `Reference No.`, `Debit / Withdrawal`, `Credit / Deposit`, `Closing Balance`.

### 8.2 Real-World Characteristics to Expect

- Column names vary by bank (`Withdrawal Amt.` vs `Debit` vs `Dr`)
- Metadata lines or headers at the top of the file (account number, statement period)
- Footers, summaries, and page breaks mixed with data
- Mixed date formats (`01/10/26`, `01-Oct-2026`)
- Amounts with commas, currency symbols, or `Dr`/`Cr` suffixes
- Multi-line narrations

### 8.3 Test Data

Participants may use **synthetic or anonymized statements**. Real statements should never be committed to a public repository or shared in a submission.

---

## 9. Expected Output and Deliverables

The submission should be a **working prototype** that demonstrates:

| # | Deliverable | Description |
|---|-------------|-------------|
| 1 | **Cleaned transaction data** | Structured, normalized transactions (viewable in the UI and/or exportable as CSV) |
| 2 | **Categorized expenses** | Every transaction assigned a category, with category-wise totals |
| 3 | **Recurring payment detection** | A list of detected recurring payments with amount and frequency |
| 4 | **Spend summary dashboard** | Income, spend, savings, top categories, biggest transactions |
| 5 | **At least three personalized insights** | Human-readable, data-grounded observations |
| 6 | **Final report or visual summary** | A shareable output (PDF, HTML, image, or a shareable dashboard view) |

### Final Deliverable

A **deployed or locally runnable application** that takes raw bank statement data and produces a clear personal finance summary showing where the user's money is going. Include a README with setup and run instructions.

---

## 10. Non-Functional Requirements

| Area | Expectation |
|------|-------------|
| **Usability** | A first-time user can go from upload to results in a few clicks with no training |
| **Performance** | A statement of several hundred to a few thousand rows is processed within a reasonable time (seconds, not minutes) |
| **Reliability** | Malformed rows or unknown formats degrade gracefully rather than crashing the app |
| **Transparency** | Users can trace a derived figure back to the source transactions |
| **Explainability** | Categorization and recurring flags can be explained (rule matched, merchant dictionary hit, or model confidence) |
| **Reproducibility** | The app can be set up and run from the README with minimal steps |
| **Maintainability** | Clear code structure, modular pipeline stages (ingest, clean, categorize, analyze, present) |

---

## 11. Privacy and Security Expectations

Bank statements are highly sensitive. A privacy-conscious design is an explicit evaluation criterion.

Solutions should consider:

- **Data minimization:** process only what is necessary; avoid storing raw statements longer than needed.
- **Local-first processing** where possible; if data is sent to an external service (such as an LLM API), clearly disclose it and minimize what is sent.
- **Masking or redaction** of account numbers, card numbers, phone numbers, and personal names before display, logging, or external calls.
- **No sensitive data in logs, repositories, or screenshots** submitted for evaluation.
- **Clear user communication:** tell users what happens to their data, and offer a way to delete it.
- **Secure handling of secrets** (API keys in environment variables, never hardcoded).
- **No unnecessary persistence:** session-only storage is acceptable and often preferred for a prototype.
- **Safe sharing:** shareable reports should let users exclude or mask sensitive details.

> **Note:** The app provides informational insights only and is **not financial, tax, or investment advice.** This should be stated in the UI or report.

---

## 12. Evaluation Criteria

Submissions will be evaluated on:

| Criterion | What evaluators look for |
|-----------|--------------------------|
| **Accuracy of transaction cleaning and categorization** | Correct parsing of dates and amounts, correct merchant extraction, and a high share of transactions placed in the right category |
| **Quality of financial insights** | Insights that are specific, correct, personalized, and genuinely useful rather than generic |
| **Ability to handle real-world messy descriptions** | Robustness to UPI strings, POS codes, truncated merchants, mixed formats, and unseen merchants |
| **Simplicity and usefulness of the user experience** | An intuitive flow, a clear dashboard, readable outputs, and easy sharing |
| **Completeness of the end-to-end workflow** | Upload → clean → categorize → recurring → metrics → insights → report, all working together |
| **Privacy-conscious handling of sensitive financial data** | Thoughtful treatment of PII, minimal data exposure, and honest disclosure |

### Suggested Scoring Rubric (Illustrative)

| Criterion | Weight |
|-----------|-------:|
| Cleaning and categorization accuracy | 25% |
| Quality of insights | 20% |
| Handling messy real-world data | 15% |
| User experience | 15% |
| End-to-end completeness | 15% |
| Privacy-conscious design | 10% |
| **Total** | **100%** |

---

## 13. Constraints and Scope

- **Prioritize a working end-to-end prototype over perfect support for every bank format.**
- Participants may choose their **own technology stack and implementation approach** (Python, JavaScript, notebooks, low-code, rules, ML, LLMs, or hybrids).
- Supporting **one well-handled statement format** is acceptable, and additional formats are a bonus.
- The solution must run **locally or be deployed**, with clear instructions.

### Out of Scope (for this challenge)

- Direct bank integrations or account aggregator (AA) APIs
- Real-time transaction feeds
- Moving money, payments, or any transactional actions
- Tax filing or regulated financial advice
- Perfect OCR for low-quality scanned statements

---

## 14. Suggested Approach (Non-Binding)

A typical pipeline:

```
Upload → Parse → Clean → Categorize → Detect Recurring → Compute Metrics → Generate Insights → Dashboard / Report
```

| Stage | Possible techniques |
|-------|--------------------|
| **Parse** | `pandas` for CSV/XLSX; `pdfplumber` or similar for text-based PDFs; header auto-detection |
| **Clean** | Regex-based noise stripping; date and number normalization; deduplication |
| **Merchant extraction** | Pattern rules for UPI/POS/NEFT narrations; fuzzy matching against a merchant dictionary |
| **Categorize** | Keyword and rule engine → merchant lookup → ML or LLM fallback for unknowns |
| **Recurring detection** | Group by normalized merchant; check amount similarity and interval regularity; keyword hints |
| **Metrics** | Aggregations by month, category, and merchant |
| **Insights** | Templated narratives from computed metrics, optionally polished by an LLM using only aggregated figures |
| **UI** | Streamlit, Gradio, Flask or FastAPI plus a front end, or a React dashboard |
| **Report** | HTML or PDF export, or a shareable image summary |

**Design tip:** use deterministic code for all arithmetic and let any LLM handle only language and fuzzy classification. This keeps numbers accurate and reduces hallucination risk.

---

## 15. Sample Messy Transaction Descriptions

Illustrative examples of what the system should be able to interpret (all fictional):

| Raw description | Expected merchant | Expected category |
|-----------------|-------------------|-------------------|
| `UPI/DR/403812345678/SWIGGY/okaxis/Payment` | Swiggy | Food |
| `POS 4521XXXXXX1234 AMAZON PAY IN` | Amazon | Shopping |
| `NACH-DR-NETFLIX COM-MUM-000123` | Netflix | Subscriptions |
| `ACH D- HDFC LTD-EMI-4567890` | HDFC Ltd | EMI |
| `NEFT-CR-ACME TECH PVT LTD-SALARY OCT` | Acme Tech | Salary |
| `UPI/DR/401234567890/ZERODHA BROKING/hdfc/SIP` | Zerodha | Investments |
| `IMPS/P2A/123456789012/RENT OCT/Landlord` | (Landlord) | Rent |
| `BILLDESK*AIRTEL POSTPAID` | Airtel | Bills |
| `UPI/DR/407654321098/IRCTC/ybl/Ticket` | IRCTC | Travel |
| `UPI/DR/409876543210/RAHUL K/okhdfc/dinner split` | Rahul K (person) | Other |

---

## 16. Edge Cases to Consider

- **Person-to-person UPI transfers:** ambiguous purpose (use Other, or a sub-label such as "Personal transfer").
- **Refunds and reversals:** a credit from a merchant should offset spend, not count as income.
- **Credit card bill payments:** paying a card bill from a bank account can double-count spend if card transactions are also analyzed. Flag as an internal transfer.
- **Self-transfers between own accounts:** should be excluded from income and spend.
- **Salary variations:** bonuses, arrears, or multiple credits in a month.
- **Variable recurring amounts:** utility or postpaid bills that change monthly.
- **Annual or quarterly payments:** insurance premiums that appear only once or twice in a statement window.
- **Statements with only one month of data:** recurring detection relies more on keywords and merchant patterns.
- **Duplicate rows or overlapping statement periods.**
- **Zero-value, failed, or pending transactions.**
- **Non-INR or foreign-currency transactions.**
- **Missing or extra columns, merged cells, and multi-line narrations.**

---

## 17. Stretch Goals

Optional enhancements that can set a submission apart:

- Support for **multiple banks and formats**, including **PDF** statements
- **User-editable categories** with learning from corrections
- **Budgeting:** set category budgets and track against them
- **Month-over-month and trend analysis** with anomaly detection (unusual spikes)
- **Forgotten-subscription finder** and potential savings estimate
- **Conversational Q&A:** "How much did I spend on food in October?"
- **Savings and goal projections**
- **Exportable and shareable report** with sensitive fields masked
- **Multilingual UI** (English and Hindi)
- **Confidence indicators** and a "needs review" queue for low-confidence categorizations

---

## 18. Submission Checklist

- [ ] Working application (deployed link or locally runnable)
- [ ] README with setup, run steps, and a short design overview
- [ ] Sample (synthetic or anonymized) input file for testing
- [ ] Cleaned transaction output viewable or exportable
- [ ] All required categories supported
- [ ] Recurring payment detection demonstrated
- [ ] Dashboard showing income, spend, savings, top categories, and biggest transactions
- [ ] At least **three** personalized, data-grounded insights
- [ ] Shareable final report or visual summary
- [ ] Privacy approach documented (what is stored, what is sent externally, what is masked)
- [ ] No real personal financial data or secrets committed to the repository
- [ ] Disclaimer that insights are informational, not financial advice

---

## 19. Glossary

| Term | Meaning |
|------|---------|
| **UPI** | Unified Payments Interface, India's instant mobile payment system |
| **NEFT / IMPS / RTGS** | Indian interbank fund transfer systems |
| **POS** | Point-of-sale card transaction |
| **EMI** | Equated Monthly Installment, a fixed loan repayment |
| **SIP** | Systematic Investment Plan, a recurring mutual fund investment |
| **NACH / ECS / ACH** | Electronic mandates used for auto-debits |
| **Narration** | The free-text description of a transaction in a bank statement |
| **Recurring transaction** | A payment that repeats at regular intervals with similar amounts |
| **Savings rate** | (Income − Spend) ÷ Income, expressed as a percentage |
| **PII** | Personally Identifiable Information |
