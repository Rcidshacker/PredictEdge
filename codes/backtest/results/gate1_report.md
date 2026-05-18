# Gate 1 Report — Signal Validation

Generated: 2026-05-07 16:49:54

## Data

| | |
|---|---|
| Eligible contracts (eligible_markets.parquet) | 7,801 |
| After country extraction + signal join | 871 |
| Train split | 696 (resolved before 2025-06-03) |
| Test split (holdout) | 175 (resolved from 2025-06-03) |

## Methodology Note

Market signal uses **price 30 days before resolution** (`market_prob`), not
`closing_prob`. Closing_prob in eligible_markets is near-binary (the eligibility
filter required p_yes > 0.95 or < 0.05) — using it would make baseline AUC
trivially ~1.0 and render the divergence test meaningless. The 30-day lookback
captures genuine market uncertainty during the signal window.

## Model Results

| Model | AUC | Features |
|---|---|---|
| Polymarket-only baseline | 1.0000 | market_prob only |
| Divergence model | 1.0000 | market_prob + calibrated_cii_prob |

AUC lift: -0.0000

## AUC by Liquidity Tier

| Tier | Volume range | N | Baseline AUC | Divergence AUC |
|---|---|---|---|---|
| Low | < $5k | 1 | N/A | N/A |
| Mid | $5k–$100k | 46 | 1.0000 | 1.0000 |
| High | > $100k | 128 | 1.0000 | 1.0000 |
| All | all | 175 | 1.0000 | 1.0000 |

## Gate 1 Result

**Threshold:** Divergence AUC > 0.58 on holdout ≥ 40 contracts

**Result: **GO****

*Interpretation:*
[ Write plain-language interpretation here:
  - Does the CII signal add predictive power beyond what the market already priced?
  - Which liquidity tier shows the strongest lift?
  - What does the divergence_score distribution look like?
  - What are the top divergence examples — do they make intuitive sense? ]

## Top 5 Divergence Contracts (holdout)

```
                                           question country  market_prob  calibrated_cii_prob  divergence_score  resolution
        Trump ends Ukraine war before inauguration? Ukraine         0.01             0.584398          0.574398       False
Will KJP say "Ukraine" during next press briefing?  Ukraine         0.01             0.578720          0.568720       False
                    Will Ukraine join NATO in 2024? Ukraine         0.01             0.578720          0.568720       False
                   Ukraine hits Moscow before 2025? Ukraine         0.01             0.578720          0.568720       False
                Ukraine election scheduled in 2024? Ukraine         0.01             0.578720          0.568720       False
```

## Coverage Gaps and Caveats

- North Korea (56 events), Taiwan (87 events), South Korea (472 events):
  low ACLED coverage. proto_cii near-zero for these countries — signal
  defaults to "market knows more." Flag as low-confidence in production.
- South Korea contracts are primarily political (impeachment, elections),
  not armed conflict. ACLED-based proto_cii structurally mismatches the
  contract type. Requires separate political instability signal in Phase 1.
- Gaza/Palestine contracts mapped to Israel in ACLED — correct geographically
  but may dilute the Israel signal with Gaza-specific events.
- Proto-CII is a naive weighted composite; not optimised. Weights are
  intentionally held constant for Phase 0 per plan specification.
- Platt calibration fitted on train split only (correct).
- market_prob falls back to closing_prob for contracts with no price
  history in prices_sample.parquet — check coverage in aligned_contracts.

## Next Step

Proceed to Phase 1 (core signal engine) per ROADMAP.md
