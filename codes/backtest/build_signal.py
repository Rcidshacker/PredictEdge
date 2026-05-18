"""
Phase 2 (Step 2.4): Aggregate acled_clean.parquet into monthly proto-CII scores.

Reads data/acled/acled_clean.parquet (produced by combine_acled.py).
Aggregates to country × month:
    fatality_sum, battle_count, protest_count, total_events,
    rolling_3m_fatalities

Proto-CII formula (full ACLED — fatalities available):
    raw_cii = fatality_sum        * 1.0
            + battle_count        * 0.5
            + protest_count       * 0.25
            + rolling_3m_fatalities * 0.3

Saves data/acled/signal_monthly.parquet. Idempotent (pass --force to rebuild).
"""

import argparse
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

SCRIPT_DIR  = Path(__file__).parent
ACLED_DIR   = SCRIPT_DIR / "data" / "acled"
INPUT_PATH  = ACLED_DIR / "acled_clean.parquet"
OUTPUT_PATH = ACLED_DIR / "signal_monthly.parquet"

# Maps acled_clean event_type values → signal buckets
# Explosions/Remote violence and Violence against civilians
# count as battle-intensity events (not protest-class)
BATTLE_TYPES  = {
    "Battles",
    "Explosions/Remote violence",
    "Violence against civilians",
}
PROTEST_TYPES = {
    "Protests",
    "Riots",
}


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def aggregate_monthly(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate cleaned ACLED events to country × month."""
    df = df.copy()
    df["event_date"] = pd.to_datetime(df["event_date"], errors="coerce")
    df = df.dropna(subset=["event_date"])
    df["month"] = df["event_date"].dt.to_period("M").astype(str)
    df["fatalities"] = pd.to_numeric(df["fatalities"], errors="coerce").fillna(0)

    monthly = (
        df.groupby(["country", "month"])
        .agg(
            fatality_sum=("fatalities", "sum"),
            battle_count=(
                "event_type",
                lambda s: s.isin(BATTLE_TYPES).sum(),
            ),
            protest_count=(
                "event_type",
                lambda s: s.isin(PROTEST_TYPES).sum(),
            ),
            total_events=("event_type", "count"),
        )
        .reset_index()
    )
    return monthly


# ---------------------------------------------------------------------------
# Fill gaps — every country gets a row for every month in range
# ---------------------------------------------------------------------------

def fill_missing_months(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    min_month = pd.Period("2020-01", freq="M")
    max_month = pd.Period(df["month"].max(), freq="M")
    all_months = [str(p) for p in pd.period_range(start=min_month, end=max_month, freq="M")]

    frames = []
    for country, group in df.groupby("country"):
        full = pd.DataFrame({"country": country, "month": all_months})
        merged = full.merge(group.drop(columns=["country"]), on="month", how="left")
        for col in ["fatality_sum", "battle_count", "protest_count", "total_events"]:
            merged[col] = merged[col].fillna(0).astype(int)
        frames.append(merged)

    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------------------
# Rolling features
# ---------------------------------------------------------------------------

def add_rolling_features(df: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for country, group in df.groupby("country"):
        g = group.sort_values("month").copy()
        g["rolling_3m_fatalities"] = (
            g["fatality_sum"].rolling(window=3, min_periods=1).sum().astype(int)
        )
        g["rolling_3m_battles"] = (
            g["battle_count"].rolling(window=3, min_periods=1).sum().astype(int)
        )
        frames.append(g)
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------------------
# Proto-CII score
# ---------------------------------------------------------------------------

def compute_proto_cii(df: pd.DataFrame) -> pd.DataFrame:
    """
    Naive weighted composite — weights intentionally not optimised for Phase 0.
    Full ACLED formula (fatalities available — not GDELT substitute).
    """
    df = df.copy()
    df["raw_cii"] = (
          df["fatality_sum"]          * 1.0
        + df["battle_count"]          * 0.5
        + df["protest_count"]         * 0.25
        + df["rolling_3m_fatalities"] * 0.3
    )

    # Min-max normalise per country so scores are comparable across countries
    # of vastly different conflict intensity (Ukraine vs Taiwan)
    frames = []
    for country, group in df.groupby("country"):
        g = group.copy()
        cii_min = g["raw_cii"].min()
        cii_max = g["raw_cii"].max()
        rng = cii_max - cii_min
        g["proto_cii"] = (g["raw_cii"] - cii_min) / rng if rng > 0 else 0.0
        frames.append(g)

    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate(df: pd.DataFrame) -> None:
    print("\nValidation summary:")
    print(f"  Rows       : {len(df):,}")
    print(f"  Countries  : {df['country'].nunique()}")
    print(f"  Date range : {df['month'].min()} → {df['month'].max()}")
    print(f"  Null raw_cii rows  : {df['raw_cii'].isna().sum()}")
    print(f"  Null proto_cii rows: {df['proto_cii'].isna().sum()}")

    print(f"\n  proto_cii stats per country:")
    print(f"  {'Country':<25} {'mean':>8} {'max':>8} {'months':>8}")
    print(f"  {'-'*25}  {'-'*8}  {'-'*8}  {'-'*8}")
    for country, g in df.groupby("country"):
        print(
            f"  {country:<25} {g['proto_cii'].mean():>8.3f} "
            f"{g['proto_cii'].max():>8.3f} {len(g):>8}"
        )

    # Warn on low-signal countries
    print("\n  Coverage warnings:")
    warned = False
    for country, g in df.groupby("country"):
        nonzero = (g["raw_cii"] > 0).sum()
        if nonzero < 6:
            print(f"    WARNING: {country} has only {nonzero} non-zero signal months")
            warned = True
    if not warned:
        print("    None.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true",
                        help="Rebuild even if output already exists")
    args = parser.parse_args()

    print("=" * 60)
    print("PredictEdge Phase 2 — Build Monthly Signal")
    print("=" * 60 + "\n")

    if OUTPUT_PATH.exists() and not args.force:
        existing = pd.read_parquet(OUTPUT_PATH)
        print(
            f"signal_monthly.parquet already exists: "
            f"{len(existing):,} rows, {existing['country'].nunique()} countries.\n"
            f"Pass --force to rebuild."
        )
        return

    if not INPUT_PATH.exists():
        print(f"ERROR: {INPUT_PATH} not found. Run combine_acled.py first.")
        sys.exit(1)

    print(f"Reading {INPUT_PATH.name}...")
    df_raw = pd.read_parquet(INPUT_PATH)
    print(f"  {len(df_raw):,} rows, {df_raw['country'].nunique()} countries\n")

    print("Aggregating to monthly...")
    df_monthly = aggregate_monthly(df_raw)
    print(f"  {len(df_monthly):,} country-month rows")

    print("Filling missing months...")
    df_filled = fill_missing_months(df_monthly)

    print("Adding rolling features...")
    df_rolled = add_rolling_features(df_filled)

    print("Computing proto-CII scores...")
    df_final = compute_proto_cii(df_rolled)

    df_final = df_final.sort_values(["country", "month"]).reset_index(drop=True)

    validate(df_final)

    pq.write_table(pa.Table.from_pandas(df_final), OUTPUT_PATH)
    size_kb = OUTPUT_PATH.stat().st_size / 1024
    print(f"\nSaved → {OUTPUT_PATH}  ({size_kb:.0f} KB)")

    # DuckDB spot-check
    path_str = str(OUTPUT_PATH).replace("\\", "/")
    con = duckdb.connect()
    top5 = con.execute(f"""
        SELECT country, month, proto_cii, fatality_sum, battle_count
        FROM read_parquet('{path_str}')
        ORDER BY proto_cii DESC
        LIMIT 5
    """).df()
    con.close()

    print("\n  Top 5 highest proto_cii rows:")
    print(top5.to_string(index=False))
    print("\nNext step: run backtest_divergence.py")


if __name__ == "__main__":
    main()
