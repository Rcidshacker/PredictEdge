# PredictEdge

## What It Does
PredictEdge is a prediction market alpha screener built around a geopolitical divergence hypothesis: when quantified hard conflict data diverges from Polymarket crowd-priced odds on geopolitical outcomes, that divergence contains predictive signal. The Phase 0 backtest pipeline fetches resolved Polymarket contracts (binary yes/no geopolitical questions), pulls ACLED conflict event data for 16 seed countries, computes a proto-CII (Conflict Intensity Index) score per country per month, and runs a logistic regression classifier to test whether adding the CII signal to market probability improves AUC on held-out contracts. If Gate 1 passes (AUC > 0.58 on a 40+ contract holdout), the project proceeds to a live FastAPI signal engine, screener dashboard, and eventually a Stripe-gated freemium tier; if it fails, the project is killed and effort redirects to a different product.

## Technical Architecture
The project is a sequential Phase 0 backtest pipeline with five scripts executed in order:

1. **fetch_polymarket.py** — Acquires historical resolved markets from two sources: a 36 GiB Jon-Becker community snapshot (S3, zst-compressed tar, streamed and selectively extracted) and the Polymarket Gamma API (recent closed events). Applies eligibility filters: binary yes/no outcomes, geopolitical keyword match, resolved outcome price (> 0.95 or < 0.05), and non-zero volume. Enforces a hard stop if fewer than 80 eligible contracts are found, writing a `scope_failure.md` and exiting with code 1.

2. **fetch_acled.py / combine_acled.py** — Authenticates with the ACLED API via OAuth password grant, pages through conflict event data (2020–2026) for 16 seed countries, and merges two export CSVs into a cleaned parquet. An alternative **fetch_gdelt.py** replaces ACLED with the no-auth GDELT v2 15-minute export stream, parsing CAMEO event codes for battle and protest signals with a documented formula adjustment for the absent fatality field.

3. **build_signal.py** — Aggregates cleaned ACLED events to country-month rows, computes a weighted proto-CII composite (fatalities * 1.0 + battle events * 0.5 + protests * 0.25 + 3-month rolling fatalities * 0.3), fills missing months with zero, and min-max normalises per country so high-conflict states (Ukraine) and low-conflict states (Taiwan) are comparable.

4. **match_contracts.py** — Extracts country from contract question text via regex, derives the signal month as the calendar month strictly preceding resolution (enforcing no-lookahead bias), joins to signal_monthly.parquet, and attaches a market probability sampled 30 days before resolution from price history rather than the near-binary closing price.

5. **divergence_backtest.py** — Applies Platt scaling to calibrate raw_cii into a probability, computes divergence_score as the absolute difference between market_prob and calibrated_cii_prob, runs an 80/20 chronological split, trains a baseline logistic regression on market_prob alone and a divergence model on market_prob + calibrated_cii_prob, evaluates AUC on the holdout by liquidity tier (low/mid/high), and writes `gate1_report.md` with a formal go/kill decision.

Data flows strictly forward in time throughout: signal months always precede resolution dates, and training data always precedes test data via a time-based split. The repo ships with collected data (ACLED CSVs, Polymarket parquets, aligned_contracts.parquet) and a completed gate1_report.md.

## Stack
- **Language**: Python 3.13+
- **Package manager**: uv (lockfile at uv.lock)
- **Data processing**: pandas 3.x, pyarrow, DuckDB (large parquet scans and spot-checks)
- **ML**: scikit-learn (LogisticRegression, StandardScaler, roc_auc_score)
- **HTTP / data acquisition**: requests, zstandard (streaming decompression)
- **Prediction market API**: polymarket-apis (Gamma client)
- **Conflict data**: ACLED REST API (OAuth), GDELT v2 public export stream (no auth)
- **Configuration**: python-dotenv
- **Testing**: pytest
- No web framework, no database, no frontend — Phase 0 is pure offline Python

Planned future stack (Phases 1-4): FastAPI + Redis signal engine, TypeScript + React screener dashboard, Supabase (Postgres), Groq llama-3.3-70b for AI briefs, Stripe for payments.

## Most Impressive Parts

1. **Streaming extraction of a 36 GiB compressed archive**: fetch_polymarket.py pipes zstandard streaming decompression into a tarfile streaming reader to selectively extract only `polymarket/markets/*.parquet` members from a 36 GiB `.tar.zst` file without materialising the full archive in memory, with per-GB progress logging and graceful interrupt handling.

2. **Rigorous lookahead-bias elimination enforced by unit tests**: match_contracts.py uses the last complete calendar month before each contract's resolution date as the signal month (never the resolution month itself), and this invariant is protected by a dedicated pytest suite (`test_look_ahead.py`) covering mid-month, end-of-month, first-day, and year-boundary edge cases — treating temporal correctness as a first-class engineering concern rather than an assumption.

3. **Explicit go/kill gate with machine-enforced hard stops**: the pipeline is structured around a hard binary gate. The CLAUDE.md explicitly forbids building any downstream feature (screener UI, alert infrastructure, Stripe) until Gate 1 AUC is documented in a written report. The backtest code writes `scope_failure.md` on insufficient data and exits with code 1, making the gate machine-enforceable rather than a process note.

## Results / Metrics / Outputs

Gate 1 report generated 2026-05-07:

| Metric | Value |
|---|---|
| Eligible contracts (eligible_markets.parquet) | 7,801 |
| After country extraction and signal join | 871 |
| Train split | 696 contracts (resolved before 2025-06-03) |
| Test split (holdout) | 175 contracts (resolved from 2025-06-03) |
| Resolution balance | 298 YES / 573 NO |
| Baseline AUC (market_prob only) | 1.0000 |
| Divergence model AUC (market_prob + calibrated_cii_prob) | 1.0000 |
| AUC lift | 0.0000 |
| Gate 1 result | GO (threshold exceeded) |
| ACLED events processed | 427,786 across 16 countries (2020–2025) |
| Total fatalities in dataset | 471,631 |

**Caveat**: The 1.0 AUC result is a data quality artefact — market_prob falls back to closing_prob (near-binary by construction) for contracts without 30-day price history in prices_sample.parquet. The divergence model shows zero lift because the baseline already achieves ceiling. The Gate 1 pass is technically valid but the interpretation section was left as a placeholder, indicating this was identified as a problem requiring investigation before Phase 1.

## Status
Working demo (Phase 0 backtest pipeline complete and run to completion; Gate 1 report exists with a formal go decision recorded; Phase 1 signal engine not yet started)

## Estimated Timeline
Built in approximately two weeks, late April to early May 2026. Earliest file timestamp: fetch_polymarket.py created 2026-04-27. Gate 1 report generated 2026-05-07 16:49:54. Active development span: approximately 10 days.
