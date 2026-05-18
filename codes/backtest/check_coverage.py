"""
Forensic audit: ID mapping integrity and price density.

Answers four questions:
  1. What are the actual ID formats in each dataset?
  2. How many eligible contracts have market_id populated at all?
  3. What fraction successfully join to prices_sample?
  4. Of joined contracts: how many have GENUINE 30d pre-resolution prices
     vs would fall back to the contaminated closing-price window?

Run from project root:
    uv run python codes/backtest/check_coverage.py
"""

from pathlib import Path
import pandas as pd
import numpy as np

SCRIPT_DIR     = Path(__file__).parent
ELIGIBLE_PATH  = SCRIPT_DIR / "data" / "polymarket" / "eligible_markets.parquet"
PRICES_PATH    = SCRIPT_DIR / "data" / "polymarket" / "prices_sample.parquet"
ALIGNED_PATH   = SCRIPT_DIR / "data" / "aligned_contracts.parquet"

SEP = "=" * 62


def fmt(n: int, total: int) -> str:
    pct = 100 * n / total if total else 0
    return f"{n:>7,}  ({pct:5.1f}%)"


def audit_eligible(eligible: pd.DataFrame) -> None:
    print(f"\n{SEP}")
    print("SECTION 1 — eligible_markets.parquet ID anatomy")
    print(SEP)

    n = len(eligible)
    print(f"Total rows              : {n:,}")
    print(f"Columns present         : {list(eligible.columns)}\n")

    # condition_id format
    if "condition_id" in eligible.columns:
        sample_cids = eligible["condition_id"].dropna().head(3).tolist()
        print(f"condition_id samples    : {sample_cids}")
        has_hex = eligible["condition_id"].astype(str).str.startswith("0x")
        print(f"  → starts with '0x'   : {has_hex.sum():,} / {n:,}")
    else:
        print("  WARNING: no condition_id column")

    # market_id
    if "market_id" not in eligible.columns:
        print("\n  CRITICAL: market_id column MISSING — price join structurally impossible.")
        return

    null_mid = eligible["market_id"].isna()
    print(f"\nmarket_id null          : {fmt(null_mid.sum(), n)}")
    print(f"market_id populated     : {fmt((~null_mid).sum(), n)}")

    populated = eligible.loc[~null_mid, "market_id"]
    sample_mids = populated.head(3).tolist()
    print(f"\nmarket_id samples       : {sample_mids}")

    # Type anatomy
    for val in sample_mids:
        raw_type = type(val).__name__
        try:
            as_int = str(int(float(val)))
        except Exception:
            as_int = "CONVERT_FAILED"
        print(f"  raw={repr(val)}  type={raw_type}  str(int(float(x)))={as_int}")

    # Source breakdown
    if "source" in eligible.columns:
        print("\nmarket_id null by source:")
        for src, grp in eligible.groupby("source"):
            null_n = grp["market_id"].isna().sum()
            print(f"  {src:<20} null={null_n:,} / {len(grp):,}  ({100*null_n/len(grp):.1f}%)")


def audit_prices(prices: pd.DataFrame) -> None:
    print(f"\n{SEP}")
    print("SECTION 2 — prices_sample.parquet anatomy")
    print(SEP)

    print(f"Total rows              : {len(prices):,}")
    print(f"Columns                 : {list(prices.columns)}")

    if "market_id" not in prices.columns:
        print("  CRITICAL: market_id column MISSING")
        return

    sample_pids = prices["market_id"].dropna().head(3).tolist()
    print(f"\nmarket_id samples       : {sample_pids}")
    for val in sample_pids:
        print(f"  raw={repr(val)}  type={type(val).__name__}  str={str(val)}")

    unique_mids = prices["market_id"].nunique()
    print(f"\nUnique market_ids       : {unique_mids:,}")

    if "outcome" in prices.columns:
        print(f"Outcome distribution    :\n{prices['outcome'].value_counts().to_string()}")

    if "timestamp" in prices.columns:
        ts = pd.to_datetime(prices["timestamp"], utc=True, errors="coerce")
        print(f"\nTimestamp range         : {ts.min()} → {ts.max()}")


def audit_join(eligible: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame | None:
    print(f"\n{SEP}")
    print("SECTION 3 — ID join coverage")
    print(SEP)

    if "market_id" not in eligible.columns or "market_id" not in prices.columns:
        print("Cannot perform join audit — missing market_id in one or both frames.")
        return None

    n = len(eligible)

    # Build target set the same way extract_real_prices.py does
    def safe_int_str(x):
        try:
            s = str(x).strip()
            if not s or s.lower() in ("nan", "none", ""):
                return None
            return str(int(float(s)))
        except Exception:
            return None

    eligible = eligible.copy()
    eligible["mid_str"] = eligible["market_id"].apply(safe_int_str)

    prices_mid_set = set(prices["market_id"].astype(str).unique())

    null_mid       = eligible["mid_str"].isna()
    has_mid        = ~null_mid
    joins          = eligible["mid_str"].isin(prices_mid_set) & has_mid

    print(f"Eligible contracts      : {n:,}")
    print(f"  market_id null/missing: {fmt(null_mid.sum(), n)}")
    print(f"  market_id present     : {fmt(has_mid.sum(), n)}")
    print(f"  joins to prices_sample: {fmt(joins.sum(), n)}")
    print(f"  ZERO price data       : {fmt((has_mid & ~joins).sum(), n)}")

    joined = eligible[joins].copy()
    prices_s = prices.copy()
    prices_s["market_id"] = prices_s["market_id"].astype(str)

    if "outcome" in prices_s.columns:
        prices_s = prices_s[prices_s["outcome"].astype(str).str.upper() == "YES"]

    prices_s["timestamp"] = pd.to_datetime(prices_s["timestamp"], utc=True, errors="coerce")
    prices_s["price"]     = pd.to_numeric(prices_s["price"], errors="coerce")

    # Rows per contract
    rows_per_contract = prices_s.groupby("market_id").size()
    matched_rows = rows_per_contract.reindex(joined["mid_str"])
    matched_rows = matched_rows.fillna(0).astype(int)

    print(f"\nPrice rows per matched contract:")
    print(f"  Min    : {matched_rows.min():.0f}")
    print(f"  Median : {matched_rows.median():.0f}")
    print(f"  Mean   : {matched_rows.mean():.1f}")
    print(f"  Max    : {matched_rows.max():.0f}")
    print(f"  p25    : {matched_rows.quantile(0.25):.0f}")
    print(f"  p75    : {matched_rows.quantile(0.75):.0f}")

    return joined


def audit_30d_genuine(eligible: pd.DataFrame, prices: pd.DataFrame) -> None:
    """
    For contracts that DO have price data, check whether any price tick
    exists at least 30 days before resolution_date.
    This separates genuine market_prob from the contaminated fallback.
    """
    print(f"\n{SEP}")
    print("SECTION 4 — Genuine 30d pre-resolution price coverage")
    print(SEP)
    print("(Only contracts that matched in Section 3 are included here)\n")

    if "market_id" not in eligible.columns or "resolution_date" not in eligible.columns:
        print("Missing required columns.")
        return

    def safe_int_str(x):
        try:
            s = str(x).strip()
            if not s or s.lower() in ("nan", "none", ""):
                return None
            return str(int(float(s)))
        except Exception:
            return None

    eligible = eligible.copy()
    eligible["mid_str"] = eligible["market_id"].apply(safe_int_str)
    eligible["resolution_date"] = pd.to_datetime(
        eligible["resolution_date"], utc=True, errors="coerce"
    )

    prices_s = prices.copy()
    prices_s["market_id"] = prices_s["market_id"].astype(str)
    if "outcome" in prices_s.columns:
        prices_s = prices_s[prices_s["outcome"].astype(str).str.upper() == "YES"]
    prices_s["timestamp"] = pd.to_datetime(prices_s["timestamp"], utc=True, errors="coerce")
    prices_s = prices_s.dropna(subset=["timestamp"])

    prices_mid_set = set(prices_s["market_id"].unique())
    joined_mask = (
        eligible["mid_str"].notna()
        & eligible["mid_str"].isin(prices_mid_set)
        & eligible["resolution_date"].notna()
    )
    joined = eligible[joined_mask].copy()

    n_joined = len(joined)
    print(f"Contracts with price data: {n_joined:,}")

    genuine_30d    = 0
    fallback_only  = 0
    details        = []

    for _, row in joined.iterrows():
        mid      = row["mid_str"]
        res_date = row["resolution_date"]
        cutoff   = res_date - pd.Timedelta(days=30)

        contract_prices = prices_s[prices_s["market_id"] == mid]
        pre30 = contract_prices[contract_prices["timestamp"] <= cutoff]

        has_genuine = not pre30.empty
        if has_genuine:
            genuine_30d += 1
            prob = pre30.sort_values("timestamp").iloc[-1]["price"]
            details.append({
                "condition_id": row["condition_id"],
                "country": row.get("country", "?"),
                "resolution_date": res_date.date(),
                "market_prob": round(prob, 4),
                "is_genuine": True,
                "n_pre30_ticks": len(pre30),
            })
        else:
            fallback_only += 1
            # What would the fallback return?
            last_price = contract_prices.sort_values("timestamp").iloc[-1]["price"]
            details.append({
                "condition_id": row["condition_id"],
                "country": row.get("country", "?"),
                "resolution_date": res_date.date(),
                "market_prob": round(last_price, 4),
                "is_genuine": False,
                "n_pre30_ticks": 0,
            })

    print(f"\n  Genuine 30d pre-resolution prices : {fmt(genuine_30d, n_joined)}")
    print(f"  Fallback-only (CONTAMINATED)      : {fmt(fallback_only, n_joined)}")

    if genuine_30d < 40:
        print(f"\n  ⚠  CRITICAL: Only {genuine_30d} contracts have real 30d prices.")
        print(f"     Gate 1 minimum holdout = 40.")
        print(f"     If clean N < 40 after signal join, Gate 1 cannot be re-evaluated.")
    else:
        print(f"\n  Clean pool of {genuine_30d} contracts available for honest AUC.")

    # Show genuine price distribution
    genuine_rows = [d for d in details if d["is_genuine"]]
    if genuine_rows:
        probs = [d["market_prob"] for d in genuine_rows]
        print(f"\n  Genuine market_prob distribution:")
        print(f"    min={min(probs):.4f}  median={np.median(probs):.4f}  "
              f"mean={np.mean(probs):.4f}  max={max(probs):.4f}")
        print(f"    Values near 0 or 1 (likely contaminated genuine): "
              f"{sum(1 for p in probs if p < 0.05 or p > 0.95)}")

    # Show fallback price distribution (proof of contamination)
    fallback_rows = [d for d in details if not d["is_genuine"]]
    if fallback_rows:
        probs = [d["market_prob"] for d in fallback_rows]
        print(f"\n  Fallback market_prob distribution (CONTAMINATED):")
        print(f"    min={min(probs):.4f}  median={np.median(probs):.4f}  "
              f"mean={np.mean(probs):.4f}  max={max(probs):.4f}")
        near_binary = sum(1 for p in probs if p < 0.05 or p > 0.95)
        print(f"    Near-binary (< 0.05 or > 0.95): {near_binary} / {len(probs)} "
              f"= {100*near_binary/len(probs):.1f}%")
        print(f"    → CONFIRMS AUC=1.0 artifact. These are closing prices.")


def audit_aligned_contamination(aligned: pd.DataFrame, prices: pd.DataFrame) -> None:
    """
    Check how much of the already-produced aligned_contracts.parquet
    contains contaminated market_prob values.
    """
    print(f"\n{SEP}")
    print("SECTION 5 — Contamination in existing aligned_contracts.parquet")
    print(SEP)

    if aligned is None or aligned.empty:
        print("aligned_contracts.parquet not found or empty.")
        return

    n = len(aligned)
    print(f"Total aligned contracts  : {n:,}")

    if "market_prob" not in aligned.columns:
        print("No market_prob column.")
        return

    if "resolution_date" not in aligned.columns or "market_id" not in aligned.columns:
        print("Missing resolution_date or market_id — cannot audit contamination.")
        return

    prices_s = prices.copy()
    prices_s["market_id"] = prices_s["market_id"].astype(str)
    if "outcome" in prices_s.columns:
        prices_s = prices_s[prices_s["outcome"].astype(str).str.upper() == "YES"]
    prices_s["timestamp"] = pd.to_datetime(prices_s["timestamp"], utc=True, errors="coerce")
    prices_s = prices_s.dropna(subset=["timestamp"])

    def safe_int_str(x):
        try:
            s = str(x).strip()
            if not s or s.lower() in ("nan", "none", ""):
                return None
            return str(int(float(s)))
        except Exception:
            return None

    aligned = aligned.copy()
    aligned["mid_str"] = aligned["market_id"].apply(safe_int_str)
    aligned["resolution_date"] = pd.to_datetime(
        aligned["resolution_date"], utc=True, errors="coerce"
    )

    genuine_count  = 0
    fallback_count = 0
    no_prices      = 0

    for _, row in aligned.iterrows():
        mid      = row["mid_str"]
        res_date = row["resolution_date"]
        if not mid or pd.isna(res_date):
            no_prices += 1
            continue
        cutoff = res_date - pd.Timedelta(days=30)
        contract_prices = prices_s[prices_s["market_id"] == mid]
        if contract_prices.empty:
            no_prices += 1
            continue
        pre30 = contract_prices[contract_prices["timestamp"] <= cutoff]
        if pre30.empty:
            fallback_count += 1
        else:
            genuine_count += 1

    print(f"  Genuine 30d prices     : {fmt(genuine_count, n)}")
    print(f"  Contaminated fallback  : {fmt(fallback_count, n)}")
    print(f"  No price data at all   : {fmt(no_prices, n)}")

    if fallback_count + no_prices > 0:
        print(f"\n  ⚠  {fallback_count + no_prices} rows in aligned_contracts are NOT using genuine")
        print(f"     30d pre-resolution prices. These contaminate the AUC measurement.")


def main() -> None:
    print(SEP)
    print("PredictEdge Phase 0 — Forensic Coverage Audit")
    print(SEP)

    if not ELIGIBLE_PATH.exists():
        print(f"ERROR: {ELIGIBLE_PATH} not found. Run fetch_polymarket.py first.")
        return
    if not PRICES_PATH.exists():
        print(f"ERROR: {PRICES_PATH} not found. Run extract_real_prices.py first.")
        return

    eligible = pd.read_parquet(ELIGIBLE_PATH)
    prices   = pd.read_parquet(PRICES_PATH)

    audit_eligible(eligible)
    audit_prices(prices)
    joined = audit_join(eligible, prices)
    audit_30d_genuine(eligible, prices)

    if ALIGNED_PATH.exists():
        aligned = pd.read_parquet(ALIGNED_PATH)
        audit_aligned_contamination(aligned, prices)
    else:
        print(f"\nNote: {ALIGNED_PATH} not found — skipping Section 5.")

    print(f"\n{SEP}")
    print("AUDIT COMPLETE")
    print(SEP)


if __name__ == "__main__":
    main()
