# Gate 1 Report — Signal Validation (Protocol Amendment)

Generated: 2026-05-18 12:17:18
Mode: CII-only signal quality test (see Methodology Note below)

## Data

| | |
|---|---|
| Eligible contracts (eligible_markets.parquet) | 12,287 |
| After country extraction + signal join | 1,120 |
| Attrition: no seed country in text | 8,477 (69%) |
| Attrition: no ACLED signal coverage | 2,690 (22%) |
| Train split | 896 (resolved before 2025-05-31) |
| Test split (holdout) | 224 (resolved from 2025-05-31) |
| Resolution balance | 384 YES / 736 NO |

## Methodology Note

**Protocol amendment from original design.**

Original methodology used `market_prob` = price 30 days before resolution to
avoid the near-binary `closing_prob` ceiling effect. That methodology requires
historical time-series price data.

**Root cause of AUC=1.0 in previous report:** `prices_sample.parquet` is a
single-day snapshot (2026-04-17), not a historical time-series. 99.2% of
eligible contracts have zero price history in this dataset. The 0.8% that did
match mostly lacked any price tick 30+ days before resolution. The `market_prob`
field in the previous run contained `closing_prob` values (near-binary by
construction) for virtually all contracts, making baseline AUC trivially ≈ 1.0.

**This run uses CII-only mode:** logistic regression on `proto_cii` alone,
compared to a stratified majority-class baseline. This tests signal quality
independently of market price data.

## CII-Only Model Results

| Model | AUC | Features |
|---|---|---|
| Stratified baseline | 0.6019 | majority class |
| CII-only model | 0.5520 | proto_cii only |

AUC lift over baseline: -0.0499

## AUC by Liquidity Tier

| Tier | Volume range | N | CII-only AUC |
|---|---|---|---|
| Low | < $5k | 12 | 0.3333 |
| Mid | $5k–$100k | 63 | 0.7500 |
| High | > $100k | 149 | 0.5140 |
| All | all | 224 | 0.5520 |

## Gate 1 Result

**Threshold:** AUC > 0.58 on holdout ≥ 40 contracts

**Result: KILL ✗**

## Interpretation

The CII-only test answers: **does ACLED conflict intensity predict whether a
geopolitical Polymarket contract resolves YES?**

- Overall YES rate: 34.3% (base rate — majority class is NO)
- CII-only AUC: 0.5520 vs baseline 0.6019
- Lift: -0.0499

**What the lift number means:**
The CII signal shows minimal lift above the majority-class baseline. This suggests proto_cii in its current form is weakly correlated with resolution outcomes across the contract universe.

**Directional evidence from the data:**
- Top quartile CII countries — YES resolution rate: 37.5%
- Bottom quartile CII countries — YES resolution rate: 32.4%
- Higher CII correlates with higher YES rates — consistent with the hypothesis.

**Why market_prob cannot be used in this run:**
**Price data limitation:** `prices_sample.parquet` is a single-day
snapshot (2026-04-17), not a historical time-series. No genuine 30-day
pre-resolution prices exist. `market_prob` falls back to `closing_prob`
for all 1,120 aligned contracts. The original divergence test
(market_prob vs CII) cannot be evaluated. This report uses the CII-only
mode as the honest Phase 0 signal quality measurement.

**What the divergence scores tell us (informational):**
- mean divergence: 0.4878  std: 0.0212
- Contracts with high divergence are those where calibrated CII and market
  closing odds disagree most. These are candidates for Phase 1 live monitoring
  once genuine pre-resolution prices are available.

**Limitations of this test:**
1. proto_cii uses arbitrary weights (1.0 / 0.5 / 0.25 / 0.3) — not optimised.
2. Three countries (North Korea, Taiwan, South Korea) have near-zero ACLED
   coverage — their CII is structurally uninformative.
3. South Korea's contracts are political (impeachment/elections), not armed
   conflict — ACLED-based CII is the wrong signal type for those.
4. Signal coverage ends 2025-05. Contracts resolving after June 2025 were
   dropped (2,690 contracts lost — 22% of eligible).


## Divergence Model (Original Design) — NOT RUN

**Reason:** Zero contracts have genuine 30d pre-resolution prices.

`prices_sample.parquet` contains a single-day snapshot (2026-04-17) with
price data for 2,088 market_ids, none of which align with eligible geopolitical
contracts at a point of genuine pre-resolution uncertainty. The `market_id` join
succeeds for only 97 of 12,287 eligible contracts (0.8%), and of those 97, only
7 have any price tick 30+ days before their resolution date — far below the
Gate 1 minimum of 40.

**To run the original divergence test:** Obtain historical daily price data for
the 1,120 aligned contracts from the Polymarket CLOB API or an equivalent source.

## Top 5 Divergence Contracts (holdout — calibrated_cii_prob vs closing_prob)

```
                                                                           question     country  market_prob  calibrated_cii_prob  divergence_score  resolution
  Will Lee Jun-seok win between 8% and 11% of the vote in the South Korea election? South Korea         0.99             0.479351          0.510649        True
                   Will Lee Jae-myung be elected the next president of South Korea? South Korea         0.99             0.479351          0.510649        True
       Will Kim Moon-soo win more than 40% of the vote in the South Korea election? South Korea         0.99             0.479351          0.510649        True
Will Lee Jae-myung win between 49% and 51% of the vote in the South Korea election? South Korea         0.99             0.479351          0.510649        True
             Will Lee Jae-myung win 45-50% of the vote in the South Korea election? South Korea         0.99             0.479351          0.510649        True
```

## Coverage Gaps and Caveats

- North Korea, Taiwan, South Korea: low ACLED coverage → proto_cii near-zero.
  Signal structurally absent; any AUC contribution from those contracts is noise.
- South Korea: political contracts (impeachment, elections) mapped to armed
  conflict signal. Wrong signal type — needs political instability index in Phase 1.
- Gaza/Palestine → mapped to Israel in ACLED. Geographically correct but dilutes
  the Israel signal with Gaza-specific events.
- Signal coverage ends 2025-05. Contracts resolving in H2 2025 onward were
  dropped (2,690 contracts, 22% attrition at Step 3).
- Platt/standard scaler fitted on train split only. Correct.
- `market_prob` in aligned_contracts.parquet = `closing_prob` for all rows
  (is_genuine_prob=False for all). Genuine historical prices needed for
  the divergence test to run.

## Next Step

KILL PredictEdge. Redirect effort to MacroJournal. Document null result.

**Before Phase 1 starts:** obtain genuine pre-resolution price history for the
1,120 aligned contracts via Polymarket CLOB API (`/prices-history` endpoint) or
Kalshi equivalent. Without this, the product's core value proposition (surfacing
market/signal divergence) cannot be validated.
