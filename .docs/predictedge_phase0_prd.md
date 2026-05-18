# PRD — PredictEdge Phase 0: Backtest Sprint
> Open-source landscape research + implementation plan for the divergence signal validation sprint
> April 2026 · Internal

---

## Problem Statement

PredictEdge's entire product thesis — that divergence between Polymarket implied probabilities and WorldMonitor geopolitical signals is informative about contract resolution — is currently **unvalidated**. Before building any product code, we must answer a single empirical question: does the signal exist?

Phase 0 is a pure Python backtest sprint. The outputs are a `gate1_report.md` with AUC, a go/kill decision, and a codebase that can be handed directly into Phase 1 if the gate passes. Nothing else.

This PRD documents the open-source landscape relevant to Phase 0 and translates that research into concrete implementation decisions.

---

## Open-Source Landscape Research

This section documents every open-source project found that is directly reusable or architecturally instructive for Phase 0.

### Tier 1 — Directly reusable code

---

#### `Jon-Becker/prediction-market-analysis`
**Repo:** `github.com/Jon-Becker/prediction-market-analysis`
**What it is:** Claims to host the largest publicly available dataset of Polymarket and Kalshi market/trade data, stored as Parquet files (DuckDB-queryable). Has a download script that pulls `data.tar.zst` from Cloudflare R2. Also ships indexers that can backfill new data from the Polymarket API and Polygon blockchain directly.

**Why it matters for Phase 0:** This solves the single biggest data risk. Issue #189 on `Polymarket/py-clob-client` confirms that the CLOB `/prices-history` endpoint returns **empty results** for most historical contracts — the endpoint is effectively broken for pre-2023 data. Jon-Becker's dataset bypasses this by indexing directly from on-chain events and Gamma API metadata. The data schema is documented: Polymarket markets are Parquet with `condition_id`, `question`, `resolution`, `end_date_iso`, `volume`, `category`, and outcome token fields. Trades have `price` (0–1 decimal), `size`, `timestamp`.

**Usage plan:**
```bash
# Install deps, download pre-built snapshot
uv sync
python scripts/download_data.py
# Result: data/polymarket/markets/*.parquet + data/polymarket/trades/*.parquet
```

**Key limitation:** The snapshot has a cut-off date. For contracts resolved after the snapshot, you'll need to run the indexer. Budget time for this in Week 1.

---

#### `warproxxx/poly_data`
**Repo:** `github.com/warproxxx/poly_data`
**What it is:** Complementary Polymarket data pipeline using the Goldsky subgraph API (now partially deprecated). Fetches order-filled events and structures them into trades. Has a downloadable snapshot (credited to @PendulumFlow) that saves 2 days of initial collection.

**Why it matters:** Use as a crosscheck on Jon-Becker's dataset, especially for the 2020–2022 FPMM-era contracts (before Polymarket migrated from AMM to CLOB). Those older contracts are structurally different and require the legacy FPMM trade schema.

**Note:** The Goldsky subgraph was deprecated. The repo's live-collection path may be broken. Use only for the pre-built snapshot.

---

#### `polymarket-apis` (PyPI)
**Package:** `pip install polymarket-apis`
**What it is:** Unified Pydantic-validated Python client covering Gamma, CLOB, Data, WebSocket, and GraphQL APIs. More ergonomic than the official `py-clob-client`. Supports pagination, filtering by `closed=true`, `archived`, start/end date windows, and ordering by volume/liquidity.

**Usage plan for Phase 0:**
```python
from polymarket_apis.gamma import GammaClient

client = GammaClient()
# Fetch all closed geopolitical markets
markets = client.get_markets(
    closed=True,
    tag_slug="geopolitics",  # or filter by category
    limit=500
)
# Each market has: condition_id, question, endDate, resolution,
# outcomePrices (closing probability array), volume
```

**Why this over py-clob-client:** `py-clob-client` has the confirmed broken history endpoint. `polymarket-apis` uses the Gamma API for market metadata (which has resolution data) and the Data API for historical portfolio data, avoiding the CLOB history gap.

---

#### `Polymarket/agents` — `GammaMarketClient`
**Repo:** `github.com/Polymarket/agents`
**What it is:** Official Polymarket AI agents repo. Contains `GammaMarketClient` in `gamma.py` — a clean class wrapping the Gamma API for market/event metadata.

**Usage plan:** Lift this class directly into `backtest/fetch_polymarket.py`. It handles event-to-market nesting, active/closed filtering, and tag-based country matching — exactly what the taxonomy mapping step needs. No need to reinvent it.

---

#### `blazeiburgess/acled` (PyPI)
**Package:** `pip install acled`
**What it is:** Unofficial Python wrapper for the ACLED API. Supports OAuth token auth (for programmatic access), country/year/event-type filtering, dyadic and monadic export formats.

**Critical pre-condition:** Requires a free myACLED account (register at `developer.acleddata.com`). ACLED data updates **weekly** — this is the temporal resolution of your WM signal for the backtest. Every divergence score must use the ACLED state as of the last weekly update *before* the contract resolution date.

**Usage plan:**
```python
from acled import AcledClient

client = AcledClient()  # reads ACLED_USERNAME + ACLED_PASSWORD from env
events = client.get_data(
    country='Ukraine',
    year=2023,
    fields='country|event_date|event_type|fatalities',
)
```

**Aggregation strategy for backtest:** Aggregate per country per month: `fatality_count`, `event_count_by_type`, `battle_count`, `protest_count`. These become the WM signal proxy for each country-period.

---

#### `datapartnership/acled_conflict_analysis`
**Repo:** `github.com/datapartnership/acled_conflict_analysis`
**What it is:** World Bank Python package — extract, aggregate, visualize ACLED data. Has pre-built aggregation utilities.

**Usage plan:** Use its aggregation module to generate monthly country-level conflict scores from raw ACLED events. This saves building the aggregation pipeline from scratch.

---

### Tier 2 — Architectural reference (do not copy, study)

---

#### `NYTEMODEONLY/polyterm`
**What to study:** Screener presets and the `market risk grading (A-F)` system. This is the closest existing implementation to PredictEdge's Phase 2 dashboard concept. Study how they rank and filter markets. Their SQLite schema for screener presets is worth referencing when building the Phase 2 contract list.

Also: their whale-tracking and `signal_age` patterns are directly analogous to PredictEdge's `signal_age_hours` freshness requirement.

---

#### `ent0n29/polybot`
**What to study:** The microservices split (`ingestor-service`, `analytics-service`, `strategy-service`). This is what a production Phase 1 signal engine looks like. Not for Phase 0 — too heavyweight. But when scoping Phase 1's FastAPI architecture, polybot's service boundaries are a good reference.

Also: their ClickHouse schema for storing market snapshots is worth reviewing before designing the Redis caching layer in Phase 1.

---

#### `evan-kolberg/prediction-market-backtesting`
**What to study:** Built on NautilusTrader with Polymarket/Kalshi adapters. Their backtest charts (equity curve, Sharpe, monthly returns) are the visual reference for what `gate1_report.md` should eventually produce if Phase 0 is extended beyond the AUC gate.

Not reusable directly — NautilusTrader is too heavy for a 2-week pure-Python sprint.

---

#### `spfunctions/prediction-markets-reading`
**What to study:** 256 curated articles on prediction market mechanics. Specifically relevant: "Building a Web Intelligence Pipeline with monitor-the-situation — divergence-aware market intelligence." This is the closest published writeup of the exact PredictEdge concept. Read it before writing any divergence computation code.

Also relevant: "Computing Cliff Risk Index from Kalshi Tickers" — the `|Δp/Δt| × τ` formula. This is a complementary signal to raw divergence that measures *rate of price change near resolution*.

---

### Critical finding: WorldMonitor CII is computed in real-time, not stored historically

The WM documentation (`worldmonitor/docs/DOCUMENTATION.md`) confirms that CII is computed from live signals: ACLED events, GDELT news velocity, AIS maritime data, military flights (OpenSky), climate anomalies. **There is no historical CII time series stored in WorldMonitor.** CII is a derived score computed at query time.

This has a direct implication for Phase 0: you cannot use WM's CII engine for the backtest. Instead, reconstruct a "proto-CII" signal from raw ACLED data:

- Monthly fatality count per country (`fatality_sum`)
- Monthly battle event count (`battle_count`)
- Monthly protest count (`protest_count`)
- 3-month rolling sum of fatalities (captures trend, not just snapshot)

This is what WM feeds into CII anyway. For backtest purposes, this approximation is sufficient.

The WM Polymarket integration (`api/polymarket.js`) already does tag-based country matching (Ukraine, Iran, China, Taiwan, etc.). When building Phase 1's live scoring, **lift this matching logic directly from WM's existing code** rather than building it from scratch.

---

## Solution

Build a minimal, auditable Python backtest pipeline in `backtest/` that:

1. Downloads Polymarket resolved contract data from Jon-Becker's dataset (or re-indexes from Gamma API if snapshot is stale)
2. Pulls ACLED event history for matching countries via the `acled` Python package
3. Constructs a monthly country-level conflict score from ACLED aggregates (proto-CII proxy)
4. Computes divergence: `|polymarket_closing_prob − platt_scaled_cii_score|`
5. Trains a logistic regression classifier with `(polymarket_prob, cii_score)` as features and contract resolution as label
6. Compares AUC against a Polymarket-only baseline
7. Outputs `backtest/results/gate1_report.md`

---

## User Stories

1. As a developer, I want to download the Jon-Becker Polymarket dataset snapshot so that I don't spend Week 1 fighting the broken CLOB history endpoint.
2. As a developer, I want to filter the Polymarket market dataset to closed, geopolitical, binary (YES/NO) contracts only so that I have a clean, matchable universe.
3. As a developer, I want to extract the country or region from each Polymarket contract question using regex + a seed keyword list so that I can match contracts to ACLED country data.
4. As a developer, I want to pull ACLED event data per country per month from 2020 to present so that I have a historical conflict signal to align with contracts.
5. As a developer, I want to aggregate ACLED events into a monthly proto-CII score (fatality count + event type breakdown) per country so that I have a structured numeric signal.
6. As a developer, I want to align each contract's closing Polymarket probability with the proto-CII score from the last complete monthly period before resolution so that there is no look-ahead bias in the divergence computation.
7. As a developer, I want to count the number of matchable resolved contracts before writing any model code so that I can assess whether the holdout set will meet the ≥40 contract gate criterion.
8. As a developer, I want to compute the divergence score for each matched contract so that I have the primary feature for the classifier.
9. As a developer, I want to fit Platt scaling on the training split only so that the CII score is calibrated to [0,1] probability without leaking the test labels.
10. As a developer, I want to train a logistic regression with `(polymarket_prob, cii_prob)` and a baseline with `(polymarket_prob)` only so that I can measure the marginal contribution of the WM signal.
11. As a developer, I want to split data using a time-based split (train on earlier contracts, test on later ones) so that the backtest reflects real-world temporal ordering.
12. As a developer, I want to compute AUC for both models on the holdout set so that I have the Gate 1 pass/fail metric.
13. As a developer, I want to stratify AUC results by Polymarket liquidity tier (low/mid/high volume) so that I can determine which market segment drives any signal.
14. As a developer, I want to document the total contract universe size, filtering funnel, and holdout size in the gate report so that the sample size claim is auditable.
15. As a developer, I want to document every coverage gap (contracts excluded, countries not in ACLED, missing closing prices) so that the result is honest about its limitations.
16. As a researcher, I want a plain-language interpretation of the AUC result so that a non-technical stakeholder can understand the go/kill recommendation.
17. As a researcher, I want a secondary analysis showing whether Polymarket prices converge toward the WM signal in the days before resolution so that there is additional evidence the signal is real (not just AUC).
18. As a developer, I want all data fetching to be idempotent (skip if already downloaded) so that I can re-run the pipeline without re-fetching expensive data.

---

## Implementation Decisions

### Module structure

```
backtest/
├── fetch_polymarket.py       # Download + filter Polymarket contracts
├── fetch_acled.py            # Pull ACLED events per country per month
├── build_signal.py           # Aggregate ACLED → proto-CII scores
├── match_contracts.py        # Country extraction + contract-signal alignment
├── divergence_backtest.py    # Feature construction, calibration, model, AUC
└── results/
    └── gate1_report.md
```

### Data source decisions

**Polymarket data:** Primary source is Jon-Becker's Parquet snapshot. Supplementary source is the `polymarket-apis` package (`GammaClient`) for contracts created after the snapshot. The CLOB `/prices-history` endpoint is explicitly **not used** — it returns empty results for most historical contracts.

**ACLED data:** `pip install acled` wrapper. Free researcher registration required. Weekly update cadence sets the maximum temporal resolution of the signal.

**WM CII:** Not used directly in Phase 0. A proto-CII is reconstructed from raw ACLED aggregates. This is architecturally equivalent and avoids the dependency on WM's live computation engine.

### Country extraction strategy

Phase 0 uses regex + a keyword seed list, not an NLP classifier. The NLP classifier is a Phase 1 task. For Phase 0, the contract universe is restricted to contracts where country extraction is unambiguous:

- Single country mentioned by ISO name or demonym ("Ukraine", "Iranian", "Venezuelan")
- Exclude multi-country contracts ("US-China", "NATO", "Russia and Belarus")
- Exclude contracts where the country is implied but not stated

This restriction reduces the universe size but eliminates the false-match risk that would corrupt the AUC.

### Look-ahead bias enforcement

For each contract with `resolution_date = D`:
- Use the ACLED monthly aggregate from the last **complete** month before `D`
- If `D = March 15`, use the February aggregate (not March)
- If `D = April 1`, use the March aggregate only if full March data is available; otherwise use February

This is enforced in `match_contracts.py` as an explicit join condition, not a convention.

### Calibration

Platt scaling is fit only on the training split. The calibration model is a `sklearn.linear_model.LogisticRegression` with one feature (raw CII score). This is separate from the main classifier.

### Classifier

Logistic regression with `(polymarket_prob, calibrated_cii_prob)` as features. No regularization tuning in Phase 0 — keep default `C=1.0`. The baseline model uses `(polymarket_prob)` only.

**Split strategy:** Time-based 80/20 split — earlier contracts in train, later in test. This is more honest than random split for temporal data. StratifiedKFold is not used in Phase 0 (insufficient data for reliable k-fold).

### Liquidity tier segmentation

```python
tiers = {
    'low':  lambda v: v < 5_000,
    'mid':  lambda v: 5_000 <= v < 100_000,
    'high': lambda v: v >= 100_000
}
```

Report AUC per tier as a secondary table in `gate1_report.md`.

### Dependencies

```
polymarket-apis     # Gamma API client
acled               # ACLED data
pandas
scikit-learn        # LogisticRegression, roc_auc_score, CalibratedClassifierCV
pyarrow             # Parquet read
duckdb              # Query Jon-Becker Parquet dataset
```

No new dependencies beyond these without explicit decision.

---

## Testing Decisions

Phase 0 is exploratory research code. Unit tests are **not required**. The gate criterion is the test.

One exception: the look-ahead bias enforcement in `match_contracts.py` must have a test because it is the highest-risk correctness issue in the entire pipeline. A single test case:
- Input: contract resolved on `2023-03-15`, ACLED data available through `2023-03-31`
- Expected: the signal used is the `2023-02` monthly aggregate, not `2023-03`

For Phase 1 (production engine code), full `pytest` coverage applies per `CLAUDE.md`.

---

## Out of Scope

- NLP contract-to-country classifier (Phase 1 task)
- Live divergence scoring (Phase 1 task)
- Any UI, dashboard, or frontend code
- Kalshi data (Phase 4 concern)
- Multi-country or multi-event contracts
- Contracts outside the geopolitical/conflict category
- WM CII live engine integration
- Redis caching layer
- FastAPI endpoints

---

## Further Notes

### The CLOB history problem is a hard blocker if Jon-Becker's dataset is insufficient

Issue #189 on `Polymarket/py-clob-client` (Nov 2025) confirms that `/prices-history` returns empty for most historical tokens. This is not a transient bug — the CLOB history endpoint only serves recent data. If the Jon-Becker snapshot does not cover enough resolved geopolitical contracts for the holdout requirement, the fallback is:

1. The `warproxxx/poly_data` snapshot for 2020–2022 FPMM-era contracts
2. Direct Polygon blockchain indexing (slow, requires a Polygon RPC endpoint)
3. Re-scoping the gate to use more recent contracts only (2023+)

**Week 1 Day 1:** Download the Jon-Becker snapshot and count matchable resolved geopolitical contracts. If count < 80, escalate immediately — the holdout will be marginal.

### ACLED weekly cadence is the binding temporal constraint

CII in WM is computed from multiple real-time sources (ACLED, GDELT, AIS, OpenSky). In the backtest, the ACLED proxy updates weekly. This means:

- For contracts that resolve within days of a triggering event, the ACLED signal won't have captured that event yet (it's coded weekly, published weekly)
- This **structurally biases against short-duration contracts** — the signal is stale exactly when the most volatile contracts resolve
- This should be documented in the report as a limitation, and the AUC result should be stratified by contract duration as well as liquidity tier

### WM's existing Polymarket tag matching is a direct code asset for Phase 1

WM's `api/polymarket.js` already filters Polymarket contracts by country tags (Ukraine, Iran, China, Taiwan, etc.) with 5-minute caching. When Phase 1 builds the live taxonomy mapper, this logic should be the starting point, not a fresh implementation. The tag-to-country mapping that WM uses is directly the seed list Phase 1 needs.

### Research context

Two recent papers (Becker, 2026; Le, 2026) using Jon-Becker's dataset confirm that prediction markets are well-calibrated on average, but show **persistent underconfidence in political markets** — prices are chronically compressed toward 50%. This is directly relevant: if Polymarket systematically underprices extreme outcomes in geopolitical contracts, WM's hard signals may diverge from Polymarket precisely in the direction that the compression creates. This is a mechanism for why the signal might exist — worth citing in the gate report if AUC passes.

---

*PredictEdge internal · Phase 0 PRD · April 2026*
