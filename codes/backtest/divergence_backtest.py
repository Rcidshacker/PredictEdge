"""
Phases 4–6: Divergence computation, classifier, AUC, and Gate 1 report.

Runs against aligned_contracts.parquet produced by match_contracts.py.
Outputs results/gate1_report.md.

Key change from original: uses market_prob (price 30d before resolution)
instead of closing_prob. closing_prob is near-binary in eligible_markets
(eligibility filter required p_yes > 0.95 or < 0.05), which makes the
baseline AUC trivially ~1.0 and renders the divergence test meaningless.
market_prob captures genuine market uncertainty.
"""

import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

SCRIPT_DIR   = Path(__file__).parent
ALIGNED_PATH = SCRIPT_DIR / "data" / "aligned_contracts.parquet"
RESULTS_DIR  = SCRIPT_DIR / "results"
REPORT_PATH  = RESULTS_DIR / "gate1_report.md"

GATE_1_AUC_THRESHOLD = 0.58
GATE_1_MIN_HOLDOUT   = 40


# ---------------------------------------------------------------------------
# Phase 4 — Divergence computation
# ---------------------------------------------------------------------------

def liquidity_tier(volume: float) -> str:
    if volume < 5_000:
        return "low"
    if volume < 100_000:
        return "mid"
    return "high"


def run_backtest(df: pd.DataFrame) -> dict:
    df = df.copy()
    df["resolution_date"] = pd.to_datetime(df["resolution_date"], utc=True)
    df = df.sort_values("resolution_date").reset_index(drop=True)

    # Phase 5.1 — liquidity tier
    df["liquidity_tier"] = df["volume"].apply(liquidity_tier)

    # Phase 4.1 — time-based 80/20 split
    split_idx  = int(len(df) * 0.80)
    train      = df.iloc[:split_idx].copy()
    test       = df.iloc[split_idx:].copy()

    print(f"Train : {len(train):,} contracts (resolved before "
          f"{train['resolution_date'].max().date()})")
    print(f"Test  : {len(test):,} contracts  (resolved from  "
          f"{test['resolution_date'].min().date()})")

    holdout_size = len(test)
    if holdout_size < GATE_1_MIN_HOLDOUT:
        print(f"\nGATE UNGRADEABLE: holdout {holdout_size} < {GATE_1_MIN_HOLDOUT}.")
        sys.exit(1)

    # Phase 4.3 — Platt scaling: raw_cii → calibrated_cii_prob
    # Fit on train only, apply to full df
    scaler = StandardScaler()
    X_cii_train = scaler.fit_transform(train[["raw_cii"]])
    y_train = train["resolution"].astype(int).values

    # class_weight='balanced' corrects for YES/NO imbalance (~27/73 split)
    platt = LogisticRegression(C=1.0, max_iter=1000, class_weight="balanced")
    platt.fit(X_cii_train, y_train)

    df["calibrated_cii_prob"] = platt.predict_proba(
        scaler.transform(df[["raw_cii"]])
    )[:, 1]

    assert ((df["calibrated_cii_prob"] >= 0) & (df["calibrated_cii_prob"] <= 1)).all()

    # Phase 4.4 — divergence score
    # market_prob = price 30d before resolution (genuine uncertainty window)
    df["divergence_score"] = np.abs(df["market_prob"] - df["calibrated_cii_prob"])

    print(f"\nDivergence stats — "
          f"mean: {df['divergence_score'].mean():.4f}  "
          f"std: {df['divergence_score'].std():.4f}  "
          f"min: {df['divergence_score'].min():.4f}  "
          f"max: {df['divergence_score'].max():.4f}")

    # Rebuild splits with new columns
    train = df.iloc[:split_idx].copy()
    test  = df.iloc[split_idx:].copy()
    y_test = test["resolution"].astype(int).values

    # Phase 5.2 — Baseline model: market_prob only
    X_train_base = train[["market_prob"]].values
    X_test_base  = test[["market_prob"]].values
    baseline_model = LogisticRegression(C=1.0, max_iter=1000)
    baseline_model.fit(X_train_base, y_train)
    baseline_auc = roc_auc_score(
        y_test, baseline_model.predict_proba(X_test_base)[:, 1]
    )

    # Phase 5.3 — Divergence model: market_prob + calibrated_cii_prob
    X_train_div = train[["market_prob", "calibrated_cii_prob"]].values
    X_test_div  = test[["market_prob", "calibrated_cii_prob"]].values
    div_model = LogisticRegression(C=1.0, max_iter=1000)
    div_model.fit(X_train_div, y_train)
    divergence_auc = roc_auc_score(
        y_test, div_model.predict_proba(X_test_div)[:, 1]
    )

    # Phase 5.4 — AUC by liquidity tier
    tier_results = []
    for tier in ["low", "mid", "high", "all"]:
        mask = np.ones(len(test), dtype=bool) if tier == "all" \
               else (test["liquidity_tier"] == tier).values
        n = mask.sum()
        if n < 2 or len(np.unique(y_test[mask])) < 2:
            tier_results.append((tier, n, float("nan"), float("nan")))
            continue
        b_auc = roc_auc_score(
            y_test[mask],
            baseline_model.predict_proba(X_test_base[mask])[:, 1]
        )
        d_auc = roc_auc_score(
            y_test[mask],
            div_model.predict_proba(X_test_div[mask])[:, 1]
        )
        tier_results.append((tier, n, b_auc, d_auc))

    # Phase 5.5 — Gate check
    gate_passed = (
        divergence_auc > GATE_1_AUC_THRESHOLD
        and holdout_size >= GATE_1_MIN_HOLDOUT
    )

    print(f"\n{'='*58}")
    print(f"{'Tier':<6} {'N':>5}   {'Baseline AUC':>12}   {'Divergence AUC':>14}")
    print(f"{'─'*58}")
    for tier, n, b, d in tier_results:
        b_s = f"{b:.4f}" if not np.isnan(b) else "   N/A"
        d_s = f"{d:.4f}" if not np.isnan(d) else "   N/A"
        print(f"{tier:<6} {n:>5}   {b_s:>12}   {d_s:>14}")
    print(f"{'='*58}")
    print(f"Holdout size   : {holdout_size}  (minimum: {GATE_1_MIN_HOLDOUT})")
    print(f"Baseline AUC   : {baseline_auc:.4f}")
    print(f"Divergence AUC : {divergence_auc:.4f}  (threshold: {GATE_1_AUC_THRESHOLD})")
    print(f"Gate 1 result  : {'PASS ✓' if gate_passed else 'FAIL ✗'}")

    return {
        "df":           df,
        "train_size":   len(train),
        "test_size":    holdout_size,
        "train_cutoff": train["resolution_date"].max(),
        "test_start":   test["resolution_date"].min(),
        "baseline_auc": baseline_auc,
        "divergence_auc": divergence_auc,
        "tier_results": tier_results,
        "gate_passed":  gate_passed,
        "total":        len(df),
        "split_idx":    split_idx,
    }


# ---------------------------------------------------------------------------
# Phase 6 — Gate 1 report
# ---------------------------------------------------------------------------

def write_gate_report(results: dict, total_eligible: int) -> None:
    r   = results
    df  = r["df"]

    tier_table = ("| Tier | Volume range | N | Baseline AUC | Divergence AUC |\n"
                  "|---|---|---|---|---|\n")
    ranges = {"low": "< $5k", "mid": "$5k–$100k", "high": "> $100k", "all": "all"}
    for tier, n, b, d in r["tier_results"]:
        b_s = f"{b:.4f}" if not np.isnan(b) else "N/A"
        d_s = f"{d:.4f}" if not np.isnan(d) else "N/A"
        tier_table += f"| {tier.capitalize()} | {ranges[tier]} | {n} | {b_s} | {d_s} |\n"

    gate_result = "**GO**" if r["gate_passed"] else "**KILL**"

    # Top divergence examples
    top_div = (
        df.nlargest(5, "divergence_score")[
            ["question", "country", "market_prob",
             "calibrated_cii_prob", "divergence_score", "resolution"]
        ].to_string(index=False)
    )

    report = f"""# Gate 1 Report — Signal Validation

Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## Data

| | |
|---|---|
| Eligible contracts (eligible_markets.parquet) | {total_eligible:,} |
| After country extraction + signal join | {r['total']:,} |
| Train split | {r['train_size']:,} (resolved before {r['train_cutoff'].date()}) |
| Test split (holdout) | {r['test_size']:,} (resolved from {r['test_start'].date()}) |

## Methodology Note

Market signal uses **price 30 days before resolution** (`market_prob`), not
`closing_prob`. Closing_prob in eligible_markets is near-binary (the eligibility
filter required p_yes > 0.95 or < 0.05) — using it would make baseline AUC
trivially ~1.0 and render the divergence test meaningless. The 30-day lookback
captures genuine market uncertainty during the signal window.

## Model Results

| Model | AUC | Features |
|---|---|---|
| Polymarket-only baseline | {r['baseline_auc']:.4f} | market_prob only |
| Divergence model | {r['divergence_auc']:.4f} | market_prob + calibrated_cii_prob |

AUC lift: {r['divergence_auc'] - r['baseline_auc']:+.4f}

## AUC by Liquidity Tier

{tier_table}
## Gate 1 Result

**Threshold:** Divergence AUC > {GATE_1_AUC_THRESHOLD} on holdout ≥ {GATE_1_MIN_HOLDOUT} contracts

**Result: {gate_result}**

*Interpretation:*
[ Write plain-language interpretation here:
  - Does the CII signal add predictive power beyond what the market already priced?
  - Which liquidity tier shows the strongest lift?
  - What does the divergence_score distribution look like?
  - What are the top divergence examples — do they make intuitive sense? ]

## Top 5 Divergence Contracts (holdout)

```
{top_div}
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
- Contracts without a genuine 30-day price history were strictly dropped 
  to prevent data leakage (no closing_prob fallback).

## Next Step

{"Proceed to Phase 1 (core signal engine) per ROADMAP.md" if r["gate_passed"]
 else "KILL PredictEdge. Redirect effort to MacroJournal (Product 01). Document null result."}
"""

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report)
    print(f"\nGate 1 report written → {REPORT_PATH}")


def main() -> None:
    if not ALIGNED_PATH.exists():
        print("ERROR: aligned_contracts.parquet not found.")
        print("Run match_contracts.py first.")
        sys.exit(1)

    df = pd.read_parquet(ALIGNED_PATH)
    print(f"Loaded {len(df):,} aligned contracts.\n")

    # Verify required columns
    required = {"resolution", "resolution_date", "market_prob",
                "raw_cii", "volume", "country"}
    missing = required - set(df.columns)
    if missing:
        print(f"ERROR: aligned_contracts missing columns: {missing}")
        print("Re-run match_contracts.py to regenerate.")
        sys.exit(1)

    results = run_backtest(df)

    eligible_path = SCRIPT_DIR / "data" / "polymarket" / "eligible_markets.parquet"
    total_eligible = (
        len(pd.read_parquet(eligible_path)) if eligible_path.exists()
        else results["total"]
    )

    write_gate_report(results, total_eligible)


if __name__ == "__main__":
    main()
