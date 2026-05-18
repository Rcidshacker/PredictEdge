# Plan: PredictEdge Phase 0 — Backtest Sprint

> Source PRD: `.docs/predictedge_phase0_prd.md`
> Docs directory: `C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\.docs`
> Working directory for all output: `backtest/`

---

## Instructions for Claude Code

You are implementing the Phase 0 backtest sprint for PredictEdge. Read
`.docs/CLAUDE.md` and `.docs/predictedge_phase0_prd.md` before writing
any code. Follow the Karpathy coding discipline in CLAUDE.md at all times:
think before coding, simplicity first, surgical changes only, define
success criteria before writing anything.

This is a pure Python research pipeline. No FastAPI, no Redis, no UI,
no database. Plain Python scripts + CSV/Parquet files on disk.

Work through the phases in order. Do NOT start Phase 2 until Phase 1's
hard stop check passes. Do NOT write model code until Phase 3 is complete.

---

## Architectural Decisions

These apply across all phases and must not be revisited mid-sprint.

- **Language:** Python 3.11+, managed with `uv`
- **Package manager:** `uv` — use `uv add <package>` for all dependencies
- **Data format:** Parquet (via `pyarrow`) for all intermediate datasets, CSV only for the final gate report tables
- **Query layer:** `duckdb` for joining and filtering Parquet files — no pandas for large joins
- **Key models (dataclasses, not ORM):**
  - `Contract`: condition_id, question, country, resolution (bool), resolution_date, closing_prob, volume
  - `AcledSignal`: country, month (YYYY-MM), fatality_sum, battle_count, protest_count, rolling_3m_fatalities
  - `AlignedRecord`: contract fields + signal fields + divergence_score
- **Environment variables:** All credentials in `.env` — never hardcoded. Required: `ACLED_USERNAME`, `ACLED_PASSWORD`
- **Idempotency rule:** Every fetch script checks if output file already exists and skips re-fetch if so. All fetches are resumable.
- **Look-ahead bias rule:** Signal date used = last complete calendar month before `resolution_date`. Enforced in `match_contracts.py`, tested explicitly.

---

## Phase 1: Data Acquisition & Scope Check

**User stories:** 1, 2, 18

### What to build

Download the Jon-Becker Polymarket dataset snapshot and supplement it
with any recent closed markets from the Gamma API. Filter to the
backtest-eligible universe: closed, binary YES/NO, geopolitical category.
Count matchable contracts. If the count is below 80, write a scope
failure report and stop — do not proceed to Phase 2.

### Steps

**Step 1.1 — Project scaffold**

Create the following directory structure. Do not create anything outside it.

```
backtest/
├── fetch_polymarket.py
├── fetch_acled.py
├── build_signal.py
├── match_contracts.py
├── divergence_backtest.py
├── data/
│   ├── polymarket/        ← downloaded Parquet files land here
│   └── acled/             ← ACLED CSVs land here
└── results/
    └── gate1_report.md    ← written in Phase 6
```

Create `pyproject.toml` with `uv init`. Add dependencies:

```
uv add polymarket-apis acled pandas pyarrow duckdb scikit-learn python-dotenv
```

**Step 1.2 — Download Jon-Becker snapshot**

In `fetch_polymarket.py`, implement:

```python
# Pseudocode — implement the actual download
# Source: github.com/Jon-Becker/prediction-market-analysis
# Dataset download URL is documented in that repo's README
# Target: backtest/data/polymarket/markets/*.parquet
#         backtest/data/polymarket/trades/*.parquet
# Idempotency: skip if backtest/data/polymarket/markets/ is non-empty
```

After download, run a DuckDB query to count the total markets:

```sql
SELECT COUNT(*) FROM 'backtest/data/polymarket/markets/*.parquet'
WHERE resolution IS NOT NULL
```

Print the count. Log it.

**Step 1.3 — Pull recent closed markets from Gamma API**

Still in `fetch_polymarket.py`, use `polymarket-apis` `GammaClient` to
fetch closed markets not in the snapshot (by checking `endDate` after
snapshot cut-off). Save to `backtest/data/polymarket/recent_markets.parquet`.

```python
from polymarket_apis.gamma import GammaClient
# Fetch closed=True, order by endDate desc
# Filter to markets with endDate after snapshot cutoff
# Save to parquet
```

**Step 1.4 — Filter to backtest universe**

In `fetch_polymarket.py`, define and apply the eligibility filter:

```python
ELIGIBLE_CATEGORIES = ["geopolitics", "politics", "world", "conflict"]

def is_eligible(market) -> bool:
    # Must be: closed, resolved (not N/A), binary YES/NO,
    # category in ELIGIBLE_CATEGORIES, volume > 0,
    # has a non-null closing probability (outcomePrices[0])
    ...
```

Save filtered universe to `backtest/data/polymarket/eligible_markets.parquet`.

Print the filtered count.

**Step 1.5 — Hard stop check**

```python
MINIMUM_CONTRACTS_REQUIRED = 80  # need ≥80 for holdout to meet ≥40 gate

eligible_count = # count from eligible_markets.parquet

if eligible_count < MINIMUM_CONTRACTS_REQUIRED:
    print(f"HARD STOP: Only {eligible_count} eligible contracts found.")
    print("Required: 80. Holdout would be below the 40-contract gate minimum.")
    print("Action: Document the gap and do not proceed to Phase 2.")
    print("See .docs/ROADMAP.md Gate 1 fail action.")
    # Write a brief scope_failure.md to backtest/results/
    # containing: total downloaded, filtered count, gap analysis
    raise SystemExit(1)

print(f"Scope check passed: {eligible_count} eligible contracts.")
print("Proceeding to Phase 2.")
```

### Acceptance criteria

- [ ] `backtest/data/polymarket/markets/*.parquet` exists and is non-empty
- [ ] `backtest/data/polymarket/eligible_markets.parquet` exists
- [ ] Running `python backtest/fetch_polymarket.py` is idempotent (second run skips download, re-runs filter)
- [ ] Script prints eligible contract count
- [ ] Script exits with code 1 and writes `backtest/results/scope_failure.md` if count < 80
- [ ] Script exits with code 0 and prints "Proceeding to Phase 2" if count ≥ 80

---

## Phase 2: ACLED Signal Pipeline

**User stories:** 4, 5, 18

### What to build

Register ACLED credentials (free researcher account at
`developer.acleddata.com`). Pull conflict event history per country
from 2020 to present. Aggregate to monthly country-level proto-CII
scores. Output is a queryable signal table that Phase 3 will join against.

### Steps

**Step 2.1 — Credentials**

Add to `.env`:
```
ACLED_USERNAME=your_email@example.com
ACLED_PASSWORD=your_password
```

**Step 2.2 — Identify country set**

From `eligible_markets.parquet`, extract the unique countries that will
be needed. This avoids pulling ACLED data for countries with no matching
Polymarket contracts.

```python
# In fetch_acled.py
# Load eligible_markets, extract country column (populated later in Phase 3)
# For Phase 2, pull a broad country set — use the top 40 countries by
# Polymarket geopolitical contract volume as the seed list
SEED_COUNTRIES = [
    "Ukraine", "Russia", "United States", "China", "Taiwan",
    "Iran", "Israel", "Venezuela", "Myanmar", "Ethiopia",
    "Sudan", "Syria", "Libya", "Yemen", "Haiti",
    "Pakistan", "Afghanistan", "Nigeria", "Somalia", "Mali",
    # expand as needed — full list should match ACLED country name format
]
```

**Step 2.3 — Pull ACLED events**

In `fetch_acled.py`:

```python
from acled import AcledClient
from dotenv import load_dotenv

load_dotenv()
client = AcledClient()  # reads ACLED_USERNAME + ACLED_PASSWORD from env

for country in SEED_COUNTRIES:
    output_path = f"backtest/data/acled/{country.lower().replace(' ', '_')}.csv"
    if Path(output_path).exists():
        continue  # idempotent skip

    events = client.get_data(
        country=country,
        year=[2020, 2021, 2022, 2023, 2024, 2025],
        fields="country|event_date|event_type|sub_event_type|fatalities",
    )
    # save to CSV
```

**Step 2.4 — Aggregate to monthly proto-CII**

In `build_signal.py`, aggregate raw events to country × month:

```python
# For each country CSV:
# - Parse event_date to YYYY-MM
# - Compute per month:
#     fatality_sum: sum of fatalities
#     battle_count: count of events where event_type == "Battles"
#     protest_count: count of events where event_type in
#                    ["Protests", "Riots"]
#     total_events: total event count
# - Compute rolling_3m_fatalities: 3-month rolling sum of fatality_sum
# - Save to backtest/data/acled/signal_monthly.parquet
```

Schema of `signal_monthly.parquet`:

```
country       str
month         str   (YYYY-MM)
fatality_sum  int
battle_count  int
protest_count int
total_events  int
rolling_3m_fatalities  int
```

### Acceptance criteria

- [ ] `backtest/data/acled/signal_monthly.parquet` exists
- [ ] Contains data for all countries in `SEED_COUNTRIES` from 2020-01 to present
- [ ] Running `python backtest/fetch_acled.py && python backtest/build_signal.py` is idempotent
- [ ] DuckDB query `SELECT DISTINCT country FROM 'backtest/data/acled/signal_monthly.parquet' ORDER BY 1` returns ≥ 15 countries
- [ ] No month has null `fatality_sum` — missing months filled with zeros, not nulls

---

## Phase 3: Contract-Signal Alignment

**User stories:** 3, 6, 7

### What to build

Extract the country from each eligible Polymarket contract using a
regex + keyword seed list. Join contracts to the ACLED monthly signal
using look-ahead-safe date logic. Count how many contracts successfully
align to a signal. Output: the aligned dataset that feeds the model.

This phase also contains the only required unit test in the sprint.

### Steps

**Step 3.1 — Country extraction**

In `match_contracts.py`, build a regex-based country extractor:

```python
# Map from country name / demonym / alias → ISO country name
COUNTRY_KEYWORDS = {
    "Ukraine": ["Ukraine", "Ukrainian"],
    "Russia": ["Russia", "Russian"],
    "Iran": ["Iran", "Iranian"],
    "Israel": ["Israel", "Israeli"],
    "Taiwan": ["Taiwan", "Taiwanese"],
    "Venezuela": ["Venezuela", "Venezuelan"],
    "China": ["China", "Chinese"],
    "Myanmar": ["Myanmar", "Burma", "Burmese"],
    # ... extend to cover all SEED_COUNTRIES
}

def extract_country(question: str) -> str | None:
    """
    Returns the matched country name if exactly one country is detected.
    Returns None if zero or multiple countries are detected (ambiguous).
    """
    matches = []
    for country, keywords in COUNTRY_KEYWORDS.items():
        if any(kw in question for kw in keywords):
            matches.append(country)
    return matches[0] if len(matches) == 1 else None
```

Apply to all eligible contracts. Log how many are:
- Matched to exactly one country
- Excluded (zero or multiple country matches)

**Step 3.2 — Look-ahead-safe signal join**

```python
from datetime import date
from dateutil.relativedelta import relativedelta

def last_complete_month_before(resolution_date: date) -> str:
    """
    Returns YYYY-MM of the last complete calendar month before resolution_date.
    Example: resolution_date=2023-03-15 → "2023-02"
    Example: resolution_date=2023-04-01 → "2023-03"
    """
    first_of_resolution_month = resolution_date.replace(day=1)
    last_complete = first_of_resolution_month - relativedelta(months=1)
    return last_complete.strftime("%Y-%m")
```

**REQUIRED TEST** — Write this before implementing the join:

```python
# In backtest/tests/test_look_ahead.py
def test_look_ahead_bias_enforcement():
    # Contract resolves March 15 → must use February signal
    assert last_complete_month_before(date(2023, 3, 15)) == "2023-02"

    # Contract resolves April 1 → must use March signal
    assert last_complete_month_before(date(2023, 4, 1)) == "2023-03"

    # Contract resolves January 5 → must use December of prior year
    assert last_complete_month_before(date(2023, 1, 5)) == "2022-12"
```

Run the test. It must pass before Step 3.3.

**Step 3.3 — Build aligned dataset**

Join each contract (with extracted country) to `signal_monthly.parquet`
using the look-ahead-safe month. Save to
`backtest/data/aligned_contracts.parquet`.

Schema:

```
condition_id     str
question         str
country          str
resolution       bool   (True = YES, False = NO)
resolution_date  date
closing_prob     float  (Polymarket closing probability, 0-1)
volume           float  (USD volume)
fatality_sum     int
battle_count     int
protest_count    int
rolling_3m_fatalities  int
signal_month     str    (the YYYY-MM used — for audit)
```

Print summary:
```
Total eligible contracts:  N
Country-matched:           N
Joined to ACLED signal:    N
Final aligned dataset:     N rows
```

### Acceptance criteria

- [ ] `backtest/tests/test_look_ahead.py` passes with `pytest`
- [ ] `extract_country()` returns `None` for "Will US-China tensions escalate?" (multi-country)
- [ ] `extract_country()` returns `"Ukraine"` for "Will Ukraine control Kherson by Dec 2023?"
- [ ] `backtest/data/aligned_contracts.parquet` exists with correct schema
- [ ] `signal_month` column matches `last_complete_month_before(resolution_date)` for every row — verify with a DuckDB spot check
- [ ] Print summary shows all four counts

---

## Phase 4: Divergence Computation & Calibration

**User stories:** 8, 9

### What to build

Compute raw divergence scores. Perform a time-based 80/20 train/test
split. Fit Platt scaling on the train split to calibrate the CII score
into a probability. Build the final feature matrix for the classifier.

### Steps

**Step 4.1 — Time-based split**

In `divergence_backtest.py`:

```python
# Sort aligned_contracts by resolution_date ascending
# Train: earliest 80% of contracts
# Test: latest 20% of contracts
# Print train/test sizes and date ranges
```

Platt scaling is fit on train only. The test split is not touched until
Phase 5.

**Step 4.2 — Build proto-CII composite score**

```python
def compute_raw_cii(row) -> float:
    """
    Simple weighted composite. Weights are intentionally naive for Phase 0.
    Phase 1 can tune these — do not optimize here.
    """
    return (
        row["fatality_sum"] * 1.0 +
        row["battle_count"] * 0.5 +
        row["protest_count"] * 0.25 +
        row["rolling_3m_fatalities"] * 0.3
    )
```

Apply to all rows. Store as `raw_cii_score` column.

**Step 4.3 — Platt calibration**

```python
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

# On TRAIN split only:
# 1. StandardScaler on raw_cii_score
# 2. Fit LogisticRegression(C=1.0) with scaled raw_cii_score as feature,
#    resolution (bool) as label
# 3. Use predict_proba() to get calibrated_cii_prob for BOTH train and test
#    (fit on train, transform all)
```

Store `calibrated_cii_prob` in the dataset.

**Step 4.4 — Divergence score**

```python
df["divergence_score"] = abs(df["closing_prob"] - df["calibrated_cii_prob"])
```

Print: mean divergence, min, max, std across the full dataset.

### Acceptance criteria

- [ ] `raw_cii_score` computed for all rows
- [ ] `calibrated_cii_prob` values are in [0.0, 1.0] range — assert this
- [ ] Platt scaling fitted exclusively on train split — no data from test split used during fit
- [ ] `divergence_score` column present on all rows
- [ ] Train/test split is deterministic (no random state) — sorted by `resolution_date`

---

## Phase 5: Classifier, AUC & Stratification

**User stories:** 10, 11, 12, 13, 17

### What to build

Train two models — a Polymarket-only baseline and a 2-feature divergence
model. Compute AUC on the holdout set. Stratify results by liquidity
tier. Run the secondary price-convergence analysis. All results are
printed to stdout and saved for the gate report.

### Steps

**Step 5.1 — Liquidity tier assignment**

```python
def liquidity_tier(volume: float) -> str:
    if volume < 5_000:   return "low"
    if volume < 100_000: return "mid"
    return "high"

df["liquidity_tier"] = df["volume"].apply(liquidity_tier)
```

**Step 5.2 — Baseline model**

```python
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

# Feature: closing_prob only
# Label: resolution (bool → int)
# Fit on train, evaluate on test

baseline_model = LogisticRegression(C=1.0)
baseline_model.fit(X_train_baseline, y_train)
baseline_proba = baseline_model.predict_proba(X_test_baseline)[:, 1]
baseline_auc = roc_auc_score(y_test, baseline_proba)
```

**Step 5.3 — Divergence model**

```python
# Features: [closing_prob, calibrated_cii_prob]
# Same train/test split

divergence_model = LogisticRegression(C=1.0)
divergence_model.fit(X_train_div, y_train)
divergence_proba = divergence_model.predict_proba(X_test_div)[:, 1]
divergence_auc = roc_auc_score(y_test, divergence_proba)
```

**Step 5.4 — AUC stratification**

For each liquidity tier (low / mid / high), compute AUC for both models
on the test contracts in that tier. Print a table:

```
Tier   N    Baseline AUC   Divergence AUC
----   ---  ------------   --------------
low    N    X.XXXX         X.XXXX
mid    N    X.XXXX         X.XXXX
high   N    X.XXXX         X.XXXX
all    N    X.XXXX         X.XXXX
```

**Step 5.5 — Gate check**

```python
GATE_1_AUC_THRESHOLD = 0.58
GATE_1_MIN_HOLDOUT   = 40

holdout_size = len(y_test)
gate_passed  = divergence_auc > GATE_1_AUC_THRESHOLD and holdout_size >= GATE_1_MIN_HOLDOUT

print(f"Holdout size:      {holdout_size}  (minimum: {GATE_1_MIN_HOLDOUT})")
print(f"Divergence AUC:    {divergence_auc:.4f}  (threshold: {GATE_1_AUC_THRESHOLD})")
print(f"Gate 1 result:     {'PASS' if gate_passed else 'FAIL'}")
```

**Step 5.6 — Secondary: price convergence analysis**

If trade-level timestamp data is available from the Jon-Becker dataset
(trades Parquet has timestamps), run this secondary check:

```python
# For each contract in test set:
# - Pull price history (from trades parquet) for the 7 days before resolution
# - Compute: did closing_prob move toward calibrated_cii_prob over those 7 days?
# - Aggregate: % of contracts where Polymarket converged toward WM signal

# This is SECONDARY — skip if trade-level timestamps are unavailable,
# document the skip in the gate report
```

### Acceptance criteria

- [ ] Both models trained with identical train/test splits
- [ ] AUC table with all four rows (low/mid/high/all) printed to stdout
- [ ] Gate check printed with explicit PASS or FAIL
- [ ] Holdout size printed and verified ≥ 40 before gate check runs
- [ ] If holdout < 40 → print "GATE UNGRADEABLE: insufficient holdout size" and exit

---

## Phase 6: Gate 1 Report

**User stories:** 14, 15, 16

### What to build

Write `backtest/results/gate1_report.md` — the only required output of
Phase 0. Must contain everything needed for a go/kill decision. This
file is the deliverable. All prior phases lead here.

### Steps

**Step 6.1 — Write the report**

Create `backtest/results/gate1_report.md` with the following structure.
Generate it programmatically from the computed values, not manually.

```markdown
# Gate 1 Report — Signal Validation

Generated: {datetime}

## Data

| | |
|---|---|
| Total Polymarket contracts downloaded | N |
| After eligibility filter (closed, binary, geo) | N |
| After country extraction | N |
| After ACLED signal join | N |
| **Final aligned dataset** | **N** |
| Train split | N (contracts resolved before {date}) |
| Test split (holdout) | N (contracts resolved after {date}) |

## Model Results

| Model | AUC | Notes |
|---|---|---|
| Polymarket-only baseline | X.XXXX | Single feature: closing_prob |
| Divergence model | X.XXXX | Features: closing_prob + calibrated_cii_prob |

## AUC by Liquidity Tier

| Tier | Volume range | N | Baseline AUC | Divergence AUC |
|---|---|---|---|---|
| Low | < $5k | N | X.XXXX | X.XXXX |
| Mid | $5k–$100k | N | X.XXXX | X.XXXX |
| High | > $100k | N | X.XXXX | X.XXXX |

## Gate 1 Result

**Threshold:** Divergence AUC > 0.58 on holdout of ≥ 40 contracts

**Result: GO / KILL**  ← fill in based on gate check

Plain-language interpretation (3–5 sentences written by the developer,
not generated): what does this AUC mean? Is the signal real? Where does
it appear strongest?

## Coverage Gaps and Caveats

- [ Document every excluded contract category ]
- [ Document countries where ACLED data was sparse or missing ]
- [ ACLED weekly update cadence: signal may be stale for short-duration contracts ]
- [ Platt calibration assumptions ]
- [ Any other limitations ]

## Secondary Analysis: Price Convergence

[ Results if run, or "Skipped: trade-level timestamps not available" ]

## Next Step

If GO: proceed to Phase 1 (core signal engine) per `.docs/ROADMAP.md`
If KILL: stop PredictEdge. Redirect full effort to MacroJournal (Product 01).
Document the null result. Do not continue.
```

### Acceptance criteria

- [ ] `backtest/results/gate1_report.md` exists and is non-empty
- [ ] All numeric fields are populated from computed values (not placeholders)
- [ ] Plain-language interpretation section is written by the developer, not left blank
- [ ] GO or KILL decision is explicitly stated
- [ ] Coverage gaps section is populated — not left as template text
- [ ] Report is self-contained: a reader with no context can understand the result

---

## Running the full pipeline

After all phases are complete, the full pipeline runs as:

```bash
cd C:\Users\Lenovo\Desktop\Code\2026\PredictEdge

python backtest/fetch_polymarket.py   # Phase 1 — exits if scope check fails
python backtest/fetch_acled.py        # Phase 2
python backtest/build_signal.py       # Phase 2
python backtest/match_contracts.py    # Phase 3
python backtest/divergence_backtest.py  # Phases 4 + 5 + 6

pytest backtest/tests/                # must pass before any merge
```

Each script is idempotent. Re-running the full sequence is safe.

---

## What "done" means for Phase 0

`backtest/results/gate1_report.md` exists, contains a documented AUC,
an explicit GO/KILL decision, and has been reviewed by at least one
other person. Done is never "it runs on my machine."
