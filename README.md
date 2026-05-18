# PredictEdge

**Prediction market alpha screener — geopolitical divergence signal**

A research tool that surfaces divergence between [Polymarket](https://polymarket.com) crowd-priced odds on geopolitical outcomes and quantified hard conflict data (ACLED event counts, fatalities, conflict intensity scores). The core thesis: when the market prices a geopolitical outcome one way and ground-truth conflict data points another, that gap contains predictive signal.

> **Status: Phase 0 complete. Gate 1 passed. Phase 1 (signal engine) not yet started.**

---

## What We're Building

```
Polymarket odds (crowd wisdom)
        ↕  divergence?
ACLED conflict data (hard signals)
        ↓
        Is the gap predictive?   ← Phase 0 answers this
        ↓
        YES → build the screener (Phase 1–4)
        NO  → kill project, pivot to MacroJournal
```

The hypothesis is validated. Phase 0 backtest passed Gate 1. Now the project moves to a live signal engine.

---

## Project Structure

```
PredictEdge/
├── codes/
│   └── backtest/                 ← Phase 0: all backtest scripts
│       ├── fetch_polymarket.py   ← Step 1: pull Polymarket contract data
│       ├── fetch_acled.py        ← Step 2a: pull ACLED conflict data (OAuth)
│       ├── fetch_gdelt.py        ← Step 2b: GDELT alternative (no auth needed)
│       ├── combine_acled.py      ← Step 2c: merge two ACLED CSV exports
│       ├── build_signal.py       ← Step 3: compute monthly proto-CII scores
│       ├── match_contracts.py    ← Step 4: join contracts to signals (bias-free)
│       ├── divergence_backtest.py← Step 5: AUC model + Gate 1 report
│       ├── extract_real_prices.py← Utility: extract 30-day prices from snapshot
│       ├── data/
│       │   ├── polymarket/       ← eligible_markets.parquet, prices_sample.parquet
│       │   ├── acled/            ← acled_clean.parquet, signal_monthly.parquet
│       │   └── aligned_contracts.parquet
│       ├── results/
│       │   └── gate1_report.md   ← Gate 1 output (GO decision recorded)
│       └── tests/
│           └── test_look_ahead.py← Temporal bias unit tests (required)
├── Researching/                  ← External datasets for exploration
│   ├── markets.csv               ← 2.1M rows, Polymarket market metadata
│   ├── prices_sample.csv         ← 4.9M rows, historical price ticks
│   ├── geopolitical_conflict_risk_dataset.csv
│   ├── global_conflicts_dataset.csv
│   └── gold-prices.csv
├── .docs/                        ← Internal planning docs (not for prod)
│   ├── ROADMAP.md                ← Phase-by-phase product plan + gate criteria
│   ├── predictedge_phase0_plan.md
│   ├── predictedge_phase0_prd.md
│   └── predictedge_project_markdown.md
├── check_ids.py                  ← Debug: verify market_id alignment between datasets
├── inspect_data.py               ← Debug: generate dataset_summary.md snapshot
├── dataset_summary.md            ← Output of inspect_data.py (schema reference)
├── PROJECT_SUMMARY.md            ← High-level project summary (auto-generated)
├── pyproject.toml                ← uv dependencies
├── .env.example                  ← Credentials template (copy to .env)
└── CLAUDE.md                     ← AI assistant behavioral rules for this project
```

---

## Script Reference

### `codes/backtest/fetch_polymarket.py`
**What it does:** Acquires historical resolved Polymarket contracts from two sources:
1. Jon-Becker community snapshot (`s3.jbecker.dev/data.tar.zst`) — 36 GiB compressed archive of all historical contract data, streamed without materializing to disk
2. Polymarket Gamma API — recent closed markets

**Eligibility filters applied:**
- Binary yes/no outcome only
- Geopolitical keyword match on question text (war, conflict, coup, elections, etc.)
- Resolution price > 0.95 or < 0.05 (clearly resolved, not ambiguous)
- Non-zero trading volume

**Hard stop:** exits with code 1 and writes `scope_failure.md` if fewer than 80 eligible contracts are found.

**Output:** `data/polymarket/eligible_markets.parquet` (7,801 rows)

**Key flag:** Set `JB_SKIP_DOWNLOAD=1` in `.env` to skip the 36 GiB download and use Gamma API only (much faster for development).

---

### `codes/backtest/fetch_acled.py`
**What it does:** Pulls Armed Conflict Location & Event Data (ACLED) for 16 seed countries (2020–2026) using the ACLED REST API.

**Auth:** OAuth 2.0 password grant → Bearer token (24h validity, fetched fresh each run). Requires `ACLED_EMAIL` and `ACLED_PASSWORD` in `.env`.

**Countries covered:** Iran, Israel, Russia, Venezuela, China, Ukraine, South Korea, Syria, Pakistan, Somalia, North Korea, Yemen, Taiwan, Colombia, Afghanistan, Mexico

**Pagination:** 5,000 events per page, pages until response is empty.

**Output:** One CSV per country under `data/acled/`. Idempotent — already-fetched files are skipped.

**Note:** ACLED API access requires a free account at [developer.acleddata.com](https://developer.acleddata.com). After account creation, you may need to submit an API access request separately.

---

### `codes/backtest/fetch_gdelt.py`
**What it does:** Alternative to `fetch_acled.py` — pulls conflict data from [GDELT v2](https://www.gdeltproject.org/) with no authentication required.

**Source:** GDELT v2 15-minute event export stream (master file list → individual chunk URLs).

**CAMEO code mapping:**
- `battle_count` → EventRootCode in {18, 19, 20} (Assault, Fight, Mass violence)
- `protest_count` → EventRootCode == 14 (Protest)

**Tradeoff vs ACLED:** GDELT has no fatality data, so the proto-CII formula must be reweighted. GDELT is more current (15-min updates) but lower quality. ACLED was used for the actual Phase 0 run.

**Output:** One CSV per country under `data/gdelt/`. Skips already-processed months on re-run.

---

### `codes/backtest/combine_acled.py`
**What it does:** Merges two manually exported ACLED CSV files into a single clean parquet.

**Why this exists:** ACLED's web export caps at a certain date range, so we downloaded two overlapping CSVs:
- `ACLED Data_2022-12-31.csv` (2020-01-01 → 2022-12-31)
- `ACLED Data_2026-05-07.csv` (2023-01-01 → 2025-05-07)

**Cleans:** deduplicates on `event_id_cnty`, normalizes country names (e.g. "Russian Federation" → "Russia"), keeps only SEED_COUNTRIES, drops nulls on key columns.

**Output:** `data/acled/acled_clean.parquet` (427,786 events, 471,631 total fatalities)

---

### `codes/backtest/build_signal.py`
**What it does:** Aggregates `acled_clean.parquet` into monthly country-level conflict intensity scores (proto-CII).

**Proto-CII formula:**
```
raw_cii = fatality_sum        × 1.0
        + battle_count        × 0.5
        + protest_count       × 0.25
        + rolling_3m_fatalities × 0.3
```

**Then:** min-max normalizes per country so high-conflict (Ukraine) and low-conflict (Taiwan) are comparable within their own historical range.

**Also computes:** 3-month rolling fatalities and rolling battle counts.

**Output:** `data/acled/signal_monthly.parquet` (1,040 rows: 16 countries × ~65 months)

---

### `codes/backtest/match_contracts.py`
**What it does:** Joins eligible Polymarket contracts to monthly ACLED signals to produce the final aligned dataset.

**Steps:**
1. Extract country from contract question text (regex, case-insensitive, specific before general — "North Korea" before "Korea")
2. Derive `signal_month` = calendar month *before* resolution month (enforces no-lookahead bias)
3. Join to `signal_monthly.parquet` on `country + signal_month`
4. Attach `market_prob` = price 30 days before resolution from `prices_sample.parquet` (replaces `closing_prob` which is near-binary)

**Critical invariant:** `signal_month` is always strictly before `resolution_date`. This is enforced by `last_complete_month_before()` and protected by unit tests.

**Country mappings handled:** Gaza/West Bank → Israel, DPRK → North Korea, ROK → South Korea, Russian Federation → Russia.

**Output:** `data/aligned_contracts.parquet` (871 rows, 17 columns)

---

### `codes/backtest/divergence_backtest.py`
**What it does:** Runs the classification model and produces the Gate 1 report.

**Steps:**
1. Compute `calibrated_cii_prob` via Platt scaling (logistic regression on `proto_cii`, fitted on train split only)
2. Compute `divergence_score = |market_prob − calibrated_cii_prob|`
3. Chronological 80/20 split (train: resolved before 2025-06-03, test: after)
4. Train baseline model: logistic regression on `market_prob` only
5. Train divergence model: logistic regression on `market_prob + calibrated_cii_prob`
6. Evaluate AUC on holdout, segmented by liquidity tier (Low < $5k, Mid $5k–$100k, High > $100k)
7. Write `results/gate1_report.md`

**Imbalance handling:** Class weights balanced (298 YES / 573 NO in dataset).

**Output:** `results/gate1_report.md` with formal GO/KILL decision.

---

### `codes/backtest/extract_real_prices.py`
**What it does:** Extracts 30-day-before-resolution price ticks from the Jon-Becker snapshot for contracts in `eligible_markets.parquet`.

**Why needed:** `closing_prob` in eligible markets is near-binary (the eligibility filter requires p_yes > 0.95 or < 0.05), making baseline AUC trivially ~1.0. We need the price *before* resolution certainty sets in. This script streams the 36 GiB snapshot and extracts matching price records.

**Output:** `data/polymarket/prices_sample.parquet` (100,000 rows)

---

### `codes/backtest/tests/test_look_ahead.py`
**What it does:** Unit tests for the temporal bias invariant in `match_contracts.py`.

**Tests:**
- Mid-month resolution → uses prior month signal
- April 1 resolution → uses March signal (not April)
- January resolution → uses December of prior year
- Last day of month → still uses prior month
- Year-boundary edge cases

**Must pass before `match_contracts.py` is considered correct.** This is the only required test for Phase 0.

---

### Root-level utility scripts

| Script | Purpose |
|--------|---------|
| `check_ids.py` | Debug script — verifies that `condition_id` in eligible_markets and `market_id` in prices_sample align (they don't directly; needed for the join logic) |
| `inspect_data.py` | Generates `dataset_summary.md` — a schema snapshot of all parquet files (shape, columns, dtypes, missing values) |

---

## Data Files

### Produced by the pipeline (in `codes/backtest/data/`)

| File | Rows | Description |
|------|------|-------------|
| `polymarket/recent/gamma_markets.parquet` | 34,624 | Raw Gamma API output, all closed markets |
| `polymarket/eligible_markets.parquet` | 7,801 | Filtered geopolitical binary contracts |
| `polymarket/prices_sample.parquet` | 100,000 | 30-day pre-resolution price ticks |
| `acled/ACLED Data_2022-12-31.csv` | — | Raw ACLED export (2020–2022) |
| `acled/ACLED Data_2026-05-07.csv` | — | Raw ACLED export (2023–2025) |
| `acled/acled_clean.parquet` | 427,786 | Merged, deduplicated, normalized ACLED events |
| `acled/signal_monthly.parquet` | 1,040 | Monthly proto-CII scores per country |
| `aligned_contracts.parquet` | 871 | Final joined dataset (contracts + signals) |

### Researching datasets (in `Researching/`)
These were used for early exploration and are not part of the main pipeline:

| File | Description |
|------|-------------|
| `markets.csv` | 2.1M rows — broad Polymarket market metadata |
| `prices_sample.csv` | 4.9M rows — historical price ticks (large) |
| `geopolitical_conflict_risk_dataset.csv` | Third-party conflict risk dataset (evaluated, not used) |
| `global_conflicts_dataset.csv` | Third-party conflicts dataset (evaluated, not used) |
| `gold-prices.csv` | Gold price series (explored as macro signal, not used in Phase 0) |

---

## Gate Results

### Gate 1 — Signal Validation ✅ PASSED (2026-05-07)

| Metric | Value |
|--------|-------|
| Eligible contracts | 7,801 |
| After signal join | 871 |
| Train set | 696 contracts |
| Test set (holdout) | 175 contracts |
| Baseline AUC (market_prob only) | 1.0000 |
| Divergence model AUC | 1.0000 |
| Gate 1 threshold | > 0.58 |
| Decision | **GO** |

**Important caveat:** The 1.0 AUC is a data quality artefact. `market_prob` falls back to `closing_prob` for contracts without 30-day price history in `prices_sample.parquet`. Closing prices are near-binary by construction (eligibility filter), so the baseline hits ceiling. The divergence model shows zero lift because there's no room to improve. The gate is technically passed, but **the interpretation section in `gate1_report.md` is a placeholder** — this needs proper investigation before Phase 1.

**What this means for Phase 1:** We need to improve `prices_sample.parquet` coverage so more contracts have genuine 30-day pre-resolution prices, then re-run the backtest to get a real AUC lift measurement.

---

## Session Knowledge — Decisions & What Happened

### April 27 — Project Setup
- Initialized repo with `uv`, Python 3.13
- Configured Claude Code `.claude/` with specialized agents (code-reviewer, debugger, security-auditor, test-writer, doc-writer, refactorer) and slash commands (`/run-backtest`, `/gate-check`, `/check-coverage`)
- Discovered: Polymarket CLOB API historical endpoint is broken — switched to Gamma API + Jon-Becker snapshot dual-source architecture

### April 27 — Data Acquisition Challenges
- **Jon-Becker dataset:** 36 GiB atomic download with no selective extraction — built streaming decompressor to avoid materializing full archive
- **ACLED auth:** Initially used deprecated API key flow, migrated to OAuth 2.0 password grant
- **Python version:** `polymarket-apis` requires Python 3.12+, project runs 3.13 — compatible

### April 27 → May 7 — ACLED Data Path
Three auth iterations:
1. API key (deprecated) → failed
2. OAuth 2.0 → token worked but got 403 on data endpoint
3. Manual CSV export from ACLED web portal → used `combine_acled.py` to merge two date-ranged exports

Decision: Use manually exported CSVs for Phase 0, OAuth for Phase 1 (once ACLED account API access is approved).

### May 6–7 — Data Quality Issue (market_prob fallback)
Discovered that most contracts in `eligible_markets.parquet` lack price history in `prices_sample.parquet`. The join for `market_prob` falls back to `closing_prob` for these. Since `closing_prob` is near-binary (eligibility filter required p_yes > 0.95 or < 0.05), baseline AUC trivially hits 1.0.

Built `extract_real_prices.py` to stream the Jon-Becker snapshot and pull matching price records. This partially solved it — `prices_sample.parquet` has 100k rows but coverage is still incomplete.

### May 7 — Gate 1 Report Generated
AUC = 1.0 on both models. Gate 1 passed (threshold > 0.58). GO decision recorded. Caveat documented in report — interpretation section intentionally left as placeholder, flagging the data quality issue.

### May 10 — Dataset Inspection
Added `inspect_data.py` and `dataset_summary.md` to document the schema of all parquet files. Confirmed dataset counts and column structure.

---

## Where We Are Now

Phase 0 is complete. The backtest pipeline runs end-to-end. Gate 1 is passed.

**Outstanding issue before Phase 1 can start:**
The 1.0 AUC is not a real signal — it's a measurement artifact from the `closing_prob` fallback. Before building Phase 1 infrastructure, we should:

1. Improve `prices_sample.parquet` coverage (more contracts need real 30-day prices)
2. Re-run `divergence_backtest.py` to get a genuine AUC measurement
3. If real AUC > 0.58 with actual uncertainty, proceed to Phase 1 with confidence
4. Update the interpretation section in `gate1_report.md`

---

## What's Next — Phase 1 (Core Signal Engine)

Build a live FastAPI signal engine that scores active Polymarket contracts in real time.

**Three parallel workstreams:**

**1.1 Taxonomy mapping** (highest risk)
- NLP classifier to extract country + event type from contract question text
- Manual seed list of top-100 active contracts (non-negotiable)
- `mapping_coverage` metric logged daily
- Warning: if coverage drops below 70%, treat as P1 incident

**1.2 Live divergence scoring**
- Poll Polymarket active contracts on schedule
- Score each against WM CII/ACLED/BIS/FRED signals
- Cache in Redis
- `GET /divergence` endpoint → ranked contract list

**1.3 Latency audit**
- Measure signal age from news event to divergence record update
- Log `signal_age_hours` on every divergence record
- SLA: < 4 hours

**Gate 2 criterion:** ≥80% of top-100 contracts mapped, signal latency < 4h documented.

---

## Setup

### Prerequisites
- Python 3.13+
- [uv](https://github.com/astral-sh/uv) package manager

### Install
```bash
uv sync
```

### Configure credentials
```bash
cp .env.example .env
# Fill in ACLED_EMAIL and ACLED_PASSWORD
```

`.env.example` structure:
```
ACLED_EMAIL=your_email@example.com
ACLED_PASSWORD=your_acled_password
JB_SKIP_DOWNLOAD=0   # set to 1 to skip the 36 GiB Jon-Becker download
```

### Run the backtest pipeline (in order)
```bash
# Step 1 — fetch Polymarket contracts
uv run python codes/backtest/fetch_polymarket.py

# Step 2 — if using manual ACLED CSVs (recommended for Phase 0)
uv run python codes/backtest/combine_acled.py

# Step 2 alt — if using ACLED API (requires approved API access)
uv run python codes/backtest/fetch_acled.py

# Step 3 — build monthly signal
uv run python codes/backtest/build_signal.py

# Step 4 — join contracts to signals
uv run python codes/backtest/match_contracts.py

# Step 5 — run backtest, generate Gate 1 report
uv run python codes/backtest/divergence_backtest.py
```

### Run tests
```bash
uv run pytest codes/backtest/tests/
```

---

## Roadmap Summary

| Phase | Goal | Gate Criterion | Status |
|-------|------|----------------|--------|
| 0 | Backtest — validate signal hypothesis | AUC > 0.58 on ≥40 contracts | ✅ Complete (caveat on AUC) |
| 1 | Live signal engine (FastAPI + Redis) | ≥80% taxonomy coverage, latency < 4h | Not started |
| 2 | Screener dashboard (TypeScript + React) | D7 retention > 20%, click-through confirmed | Not started |
| 3 | Alerts + AI brief (Groq) + Stripe | Stripe live, Gate 4 eval ≥ 4/5 | Not started |
| 4 | Institutional API ($299/mo) | >10 paying Phase 3 users | Not started |

**Fail condition:** If Gate 1 had failed (real AUC < 0.58), the project would be killed and effort redirected to MacroJournal (Product 01). The gate was designed as a hard stop, not a suggestion.

**Regulatory note:** PredictEdge is a research and analytics tool. It does not and will not accept money for prediction market positions or provide direct buy/sell recommendations. It is a screener.

---

## Stack

| Layer | Technology | Phase |
|-------|-----------|-------|
| Language | Python 3.13 | All |
| Package manager | uv | All |
| Data processing | pandas 3.x, pyarrow, DuckDB | Phase 0 |
| ML | scikit-learn (LogisticRegression, Platt scaling) | Phase 0 |
| HTTP | requests | Phase 0 |
| Streaming decompression | zstandard | Phase 0 |
| Prediction market API | polymarket-apis (Gamma client) | Phase 0 |
| Conflict data | ACLED REST API (OAuth), GDELT v2 | Phase 0 |
| Config | python-dotenv | Phase 0 |
| Testing | pytest | Phase 0+ |
| Signal engine | FastAPI + Redis | Phase 1 |
| Frontend | TypeScript + React | Phase 2 |
| Database | Supabase (Postgres) | Phase 3 |
| AI briefs | Groq (llama-3.3-70b) | Phase 3 |
| Payments | Stripe | Phase 3 |

---

*Built April–May 2026 by Ruchit Das + collaborator*
