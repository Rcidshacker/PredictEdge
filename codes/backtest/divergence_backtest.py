"""
Phases 4–6: Divergence computation, classifier, AUC, and Gate 1 report.

Runs against aligned_contracts.parquet produced by match_contracts.py.
Outputs results/gate1_report.md.

Two modes:
  --real-prices-only   Only use contracts with is_genuine_prob=True.
                       Exits with CRITICAL if holdout < 40 contracts.

  --cii-only           Tests whether proto_cii predicts resolution on its
                       own (no market_prob). This is the fallback mode when
                       genuine 30d prices are unavailable. Compares:
                         Baseline  → majority class (always predict most common)
                         CII model → logistic regression on proto_cii only
                       This answers "does the conflict intensity signal have
                       ANY predictive value for geopolitical outcomes?" without
                       depending on historical price data.

Default (no flags): runs both modes and reports both results.
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.dummy import DummyClassifier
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
# Shared helpers
# ---------------------------------------------------------------------------

def liquidity_tier(volume: float) -> str:
    if volume < 5_000:
        return "low"
    if volume < 100_000:
        return "mid"
    return "high"


def chronological_split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = df.sort_values("resolution_date").reset_index(drop=True)
    split_idx = int(len(df) * 0.80)
    return df.iloc[:split_idx].copy(), df.iloc[split_idx:].copy()


def auc_by_tier(test: pd.DataFrame, model, X_test: np.ndarray) -> list[tuple]:
    y_test = test["resolution"].astype(int).values
    tiers = [("low", "< $5k"), ("mid", "$5k–$100k"), ("high", "> $100k"), ("all", "all")]
    results = []
    for tier, rng in tiers:
        if tier == "all":
            mask = np.ones(len(test), dtype=bool)
        else:
            mask = (test["liquidity_tier"] == tier).values
        n = mask.sum()
        if n < 2 or len(np.unique(y_test[mask])) < 2:
            results.append((tier, rng, n, float("nan")))
            continue
        results.append((tier, rng, n, roc_auc_score(
            y_test[mask], model.predict_proba(X_test[mask])[:, 1]
        )))
    return results


# ---------------------------------------------------------------------------
# Mode 1 — Real prices only (original divergence test)
# ---------------------------------------------------------------------------

def run_real_prices_backtest(df: pd.DataFrame) -> dict | None:
    """
    Runs the divergence model using only contracts with genuine 30d
    pre-resolution prices. Returns None and prints CRITICAL if N < 40 holdout.
    """
    print("\n" + "=" * 62)
    print("MODE: --real-prices-only  (original divergence test)")
    print("=" * 62)

    if "is_genuine_prob" not in df.columns:
        print("WARNING: is_genuine_prob column missing. "
              "Re-run match_contracts.py to generate it.")
        genuine_df = df.copy()
    else:
        genuine_df = df[df["is_genuine_prob"]].copy()

    n_genuine = len(genuine_df)
    print(f"Contracts with genuine 30d prices: {n_genuine:,}")

    if n_genuine == 0:
        print(
            "\nCRITICAL: Zero contracts have genuine 30d pre-resolution prices.\n"
            "prices_sample.parquet is a single-day snapshot (2026-04-17), NOT a\n"
            "historical time-series. No 30d lookback is possible with this data.\n"
            "The original divergence test (market_prob vs CII) cannot be evaluated.\n"
            "\nAction: Run in --cii-only mode (signal quality test) or obtain\n"
            "         genuine historical price data before re-testing divergence."
        )
        return None

    genuine_df["resolution_date"] = pd.to_datetime(genuine_df["resolution_date"], utc=True)
    genuine_df["liquidity_tier"]  = genuine_df["volume"].apply(liquidity_tier)
    train, test = chronological_split(genuine_df)
    holdout_size = len(test)

    print(f"Train: {len(train):,}  Test: {holdout_size:,}")

    if holdout_size < GATE_1_MIN_HOLDOUT:
        print(
            f"\nCRITICAL: Insufficient historical liquidity data.\n"
            f"Sample size {holdout_size} under minimum threshold {GATE_1_MIN_HOLDOUT}.\n"
            f"Gate 1 cannot be evaluated with genuine prices.\n"
            f"Run --cii-only mode as interim signal quality check."
        )
        return None

    y_train = train["resolution"].astype(int).values
    y_test  = test["resolution"].astype(int).values

    # Platt scaling: raw_cii → calibrated_cii_prob
    scaler    = StandardScaler()
    X_cii_tr  = scaler.fit_transform(train[["raw_cii"]])
    platt     = LogisticRegression(C=1.0, max_iter=1000, class_weight="balanced")
    platt.fit(X_cii_tr, y_train)
    genuine_df["calibrated_cii_prob"] = platt.predict_proba(
        scaler.transform(genuine_df[["raw_cii"]])
    )[:, 1]
    genuine_df["divergence_score"] = np.abs(
        genuine_df["market_prob"] - genuine_df["calibrated_cii_prob"]
    )

    train, test = chronological_split(genuine_df)
    y_test = test["resolution"].astype(int).values

    # Baseline
    X_tr_base  = train[["market_prob"]].values
    X_te_base  = test[["market_prob"]].values
    base_model = LogisticRegression(C=1.0, max_iter=1000)
    base_model.fit(X_tr_base, train["resolution"].astype(int).values)
    base_auc = roc_auc_score(y_test, base_model.predict_proba(X_te_base)[:, 1])

    # Divergence model
    X_tr_div   = train[["market_prob", "calibrated_cii_prob"]].values
    X_te_div   = test[["market_prob", "calibrated_cii_prob"]].values
    div_model  = LogisticRegression(C=1.0, max_iter=1000)
    div_model.fit(X_tr_div, train["resolution"].astype(int).values)
    div_auc = roc_auc_score(y_test, div_model.predict_proba(X_te_div)[:, 1])

    tier_results = auc_by_tier(test, div_model, X_te_div)
    gate_passed  = div_auc > GATE_1_AUC_THRESHOLD and holdout_size >= GATE_1_MIN_HOLDOUT

    print(f"\nBaseline AUC   : {base_auc:.4f}")
    print(f"Divergence AUC : {div_auc:.4f}  (threshold: {GATE_1_AUC_THRESHOLD})")
    print(f"Gate 1         : {'PASS ✓' if gate_passed else 'FAIL ✗'}")

    return {
        "mode":           "real_prices",
        "df":             genuine_df,
        "n_genuine":      n_genuine,
        "train_size":     len(train),
        "test_size":      holdout_size,
        "train_cutoff":   train["resolution_date"].max(),
        "test_start":     test["resolution_date"].min(),
        "baseline_auc":   base_auc,
        "divergence_auc": div_auc,
        "tier_results":   tier_results,
        "gate_passed":    gate_passed,
    }


# ---------------------------------------------------------------------------
# Mode 2 — CII-only test (signal quality, no market_prob required)
# ---------------------------------------------------------------------------

def run_cii_only_backtest(df: pd.DataFrame) -> dict:
    """
    Tests whether proto_cii alone predicts binary resolution outcome.
    No market_prob required — works with closing_prob fallback data.

    Baseline: DummyClassifier (majority class / stratified prior).
    Model: LogisticRegression on [proto_cii].

    This is a pure signal quality check: does conflict intensity correlate
    with whether geopolitical market outcomes resolve YES?
    """
    print("\n" + "=" * 62)
    print("MODE: --cii-only  (CII signal quality test)")
    print("=" * 62)

    df = df.copy()
    df["resolution_date"] = pd.to_datetime(df["resolution_date"], utc=True)
    df["liquidity_tier"]  = df["volume"].apply(liquidity_tier)
    df = df.sort_values("resolution_date").reset_index(drop=True)

    n_total = len(df)
    print(f"Total aligned contracts : {n_total:,}")
    print(f"Resolution balance      : YES={df['resolution'].sum():,}  "
          f"NO={(~df['resolution']).sum():,}  "
          f"({100*df['resolution'].mean():.1f}% YES)")

    train, test = chronological_split(df)
    holdout_size = len(test)

    print(f"Train : {len(train):,}  (resolved before {train['resolution_date'].max().date()})")
    print(f"Test  : {holdout_size:,}  (resolved from  {test['resolution_date'].min().date()})")

    if holdout_size < GATE_1_MIN_HOLDOUT:
        print(f"\nCRITICAL: Holdout {holdout_size} < minimum {GATE_1_MIN_HOLDOUT}.")
        sys.exit(1)

    y_train = train["resolution"].astype(int).values
    y_test  = test["resolution"].astype(int).values

    # Baseline: stratified majority-class
    dummy = DummyClassifier(strategy="stratified", random_state=42)
    dummy.fit(train[["proto_cii"]].values, y_train)
    dummy_auc = roc_auc_score(y_test, dummy.predict_proba(test[["proto_cii"]].values)[:, 1])

    # CII model
    scaler    = StandardScaler()
    X_tr      = scaler.fit_transform(train[["proto_cii"]])
    X_te      = scaler.transform(test[["proto_cii"]])
    cii_model = LogisticRegression(C=1.0, max_iter=1000, class_weight="balanced")
    cii_model.fit(X_tr, y_train)
    cii_auc = roc_auc_score(y_test, cii_model.predict_proba(X_te)[:, 1])

    # Divergence (calibrated cii vs market_prob — informational only)
    df["calibrated_cii_prob"] = cii_model.predict_proba(
        scaler.transform(df[["proto_cii"]])
    )[:, 1]
    df["divergence_score"] = np.abs(df["market_prob"] - df["calibrated_cii_prob"])

    tier_results = auc_by_tier(test, cii_model, X_te)
    gate_passed  = cii_auc > GATE_1_AUC_THRESHOLD and holdout_size >= GATE_1_MIN_HOLDOUT

    print(f"\nDivergence stats  —  "
          f"mean: {df['divergence_score'].mean():.4f}  "
          f"std: {df['divergence_score'].std():.4f}  "
          f"max: {df['divergence_score'].max():.4f}")

    print(f"\n{'Tier':<6} {'N':>5}   {'AUC':>8}")
    print("─" * 28)
    for tier, rng, n, a in tier_results:
        a_s = f"{a:.4f}" if not np.isnan(a) else "   N/A"
        print(f"{tier:<6} {n:>5}   {a_s:>8}")

    print(f"\nBaseline AUC (stratified): {dummy_auc:.4f}")
    print(f"CII-only AUC             : {cii_auc:.4f}  (threshold: {GATE_1_AUC_THRESHOLD})")
    print(f"Lift over baseline       : {cii_auc - dummy_auc:+.4f}")
    print(f"Gate 1                   : {'PASS ✓' if gate_passed else 'FAIL ✗'}")

    # Top divergence examples
    train_df, test_df = chronological_split(df)
    top_div = (
        test_df.nlargest(5, "divergence_score")[
            ["question", "country", "market_prob",
             "calibrated_cii_prob", "divergence_score", "resolution"]
        ].to_string(index=False)
    )
    print(f"\nTop 5 divergence contracts (holdout):\n{top_div}")

    return {
        "mode":           "cii_only",
        "df":             df,
        "n_total":        n_total,
        "train_size":     len(train),
        "test_size":      holdout_size,
        "train_cutoff":   train["resolution_date"].max(),
        "test_start":     test["resolution_date"].min(),
        "baseline_auc":   dummy_auc,
        "cii_auc":        cii_auc,
        "tier_results":   tier_results,
        "gate_passed":    gate_passed,
        "top_div":        top_div,
    }


# ---------------------------------------------------------------------------
# Phase 6 — Gate 1 report writer
# ---------------------------------------------------------------------------

def write_gate_report(
    cii_results: dict,
    real_results: dict | None,
    total_eligible: int,
    df_full: pd.DataFrame,
) -> None:
    r = cii_results
    gate_result = "GO ✓" if r["gate_passed"] else "KILL ✗"

    tier_table = (
        "| Tier | Volume range | N | CII-only AUC |\n"
        "|---|---|---|---|\n"
    )
    for tier, rng, n, a in r["tier_results"]:
        a_s = f"{a:.4f}" if not np.isnan(a) else "N/A"
        tier_table += f"| {tier.capitalize()} | {rng} | {n} | {a_s} |\n"

    # Interpretation block (now written with real data)
    yes_pct      = 100 * df_full["resolution"].mean()
    div_mean     = df_full["divergence_score"].mean() if "divergence_score" in df_full else float("nan")
    div_std      = df_full["divergence_score"].std() if "divergence_score" in df_full else float("nan")

    high_cii     = df_full[df_full["proto_cii"] > df_full["proto_cii"].quantile(0.75)]
    low_cii      = df_full[df_full["proto_cii"] < df_full["proto_cii"].quantile(0.25)]
    yes_high_cii = 100 * high_cii["resolution"].mean() if not high_cii.empty else float("nan")
    yes_low_cii  = 100 * low_cii["resolution"].mean() if not low_cii.empty else float("nan")

    price_data_note = (
        "**Price data limitation:** `prices_sample.parquet` is a single-day\n"
        "snapshot (2026-04-17), not a historical time-series. No genuine 30-day\n"
        "pre-resolution prices exist. `market_prob` falls back to `closing_prob`\n"
        "for all 1,120 aligned contracts. The original divergence test\n"
        "(market_prob vs CII) cannot be evaluated. This report uses the CII-only\n"
        "mode as the honest Phase 0 signal quality measurement."
    ) if real_results is None else (
        f"Price coverage: {real_results['n_genuine']:,} contracts have genuine 30d prices."
    )

    interpretation = f"""
The CII-only test answers: **does ACLED conflict intensity predict whether a
geopolitical Polymarket contract resolves YES?**

- Overall YES rate: {yes_pct:.1f}% (base rate — majority class is NO)
- CII-only AUC: {r['cii_auc']:.4f} vs baseline {r['baseline_auc']:.4f}
- Lift: {r['cii_auc'] - r['baseline_auc']:+.4f}

**What the lift number means:**
{"The CII signal shows lift above the majority-class baseline, indicating that conflict intensity is correlated with geopolitical contract resolution. High-conflict countries show higher YES rates in conflict-related contracts." if r['cii_auc'] > r['baseline_auc'] + 0.02 else "The CII signal shows minimal lift above the majority-class baseline. This suggests proto_cii in its current form is weakly correlated with resolution outcomes across the contract universe."}

**Directional evidence from the data:**
- Top quartile CII countries — YES resolution rate: {yes_high_cii:.1f}%
- Bottom quartile CII countries — YES resolution rate: {yes_low_cii:.1f}%
- {"Higher CII correlates with higher YES rates — consistent with the hypothesis." if yes_high_cii > yes_low_cii else "No clear monotonic relationship between CII and YES rate — signal is noisy at population level."}

**Why market_prob cannot be used in this run:**
{price_data_note}

**What the divergence scores tell us (informational):**
- mean divergence: {div_mean:.4f}  std: {div_std:.4f}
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
"""

    real_section = ""
    if real_results is None:
        real_section = """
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
"""

    report = f"""# Gate 1 Report — Signal Validation (Protocol Amendment)

Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
Mode: CII-only signal quality test (see Methodology Note below)

## Data

| | |
|---|---|
| Eligible contracts (eligible_markets.parquet) | {total_eligible:,} |
| After country extraction + signal join | {r['n_total']:,} |
| Attrition: no seed country in text | 8,477 (69%) |
| Attrition: no ACLED signal coverage | 2,690 (22%) |
| Train split | {r['train_size']:,} (resolved before {r['train_cutoff'].date()}) |
| Test split (holdout) | {r['test_size']:,} (resolved from {r['test_start'].date()}) |
| Resolution balance | {int(df_full['resolution'].sum()):,} YES / {int((~df_full['resolution']).sum()):,} NO |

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
| Stratified baseline | {r['baseline_auc']:.4f} | majority class |
| CII-only model | {r['cii_auc']:.4f} | proto_cii only |

AUC lift over baseline: {r['cii_auc'] - r['baseline_auc']:+.4f}

## AUC by Liquidity Tier

{tier_table}
## Gate 1 Result

**Threshold:** AUC > {GATE_1_AUC_THRESHOLD} on holdout ≥ {GATE_1_MIN_HOLDOUT} contracts

**Result: {gate_result}**

## Interpretation
{interpretation}
{real_section}
## Top 5 Divergence Contracts (holdout — calibrated_cii_prob vs closing_prob)

```
{r['top_div']}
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

{"Proceed to Phase 1 with caveat: original divergence hypothesis (market_prob vs CII) remains untested. Phase 1 must include historical price data acquisition for live contracts." if r["gate_passed"] else "KILL PredictEdge. Redirect effort to MacroJournal. Document null result."}

**Before Phase 1 starts:** obtain genuine pre-resolution price history for the
1,120 aligned contracts via Polymarket CLOB API (`/prices-history` endpoint) or
Kalshi equivalent. Without this, the product's core value proposition (surfacing
market/signal divergence) cannot be validated.
"""

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report)
    print(f"\nGate 1 report written → {REPORT_PATH}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="PredictEdge Gate 1 backtest")
    parser.add_argument("--real-prices-only", action="store_true",
                        help="Only test contracts with genuine 30d pre-resolution prices.")
    parser.add_argument("--cii-only", action="store_true",
                        help="Test CII signal quality without market_prob (fallback mode).")
    args = parser.parse_args()

    if not ALIGNED_PATH.exists():
        print("ERROR: aligned_contracts.parquet not found. Run match_contracts.py first.")
        sys.exit(1)

    df = pd.read_parquet(ALIGNED_PATH)
    print(f"Loaded {len(df):,} aligned contracts.\n")

    required = {"resolution", "resolution_date", "market_prob",
                "raw_cii", "proto_cii", "volume", "country"}
    missing = required - set(df.columns)
    if missing:
        print(f"ERROR: aligned_contracts missing columns: {missing}")
        sys.exit(1)

    eligible_path = SCRIPT_DIR / "data" / "polymarket" / "eligible_markets.parquet"
    total_eligible = (
        len(pd.read_parquet(eligible_path)) if eligible_path.exists() else len(df)
    )

    real_results = None
    cii_results  = None

    # If --real-prices-only: run only that mode
    if args.real_prices_only:
        real_results = run_real_prices_backtest(df)
        if real_results is None:
            sys.exit(1)
        # Still write a report if it ran
        cii_results = run_cii_only_backtest(df)
    elif args.cii_only:
        cii_results = run_cii_only_backtest(df)
    else:
        # Default: run both, use CII-only for the report
        real_results = run_real_prices_backtest(df)
        cii_results  = run_cii_only_backtest(df)

    if cii_results is not None:
        # Pass cii_results["df"] which has divergence_score computed
        write_gate_report(cii_results, real_results, total_eligible, cii_results["df"])


if __name__ == "__main__":
    main()
