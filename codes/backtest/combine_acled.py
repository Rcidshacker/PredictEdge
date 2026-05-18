"""
combine_acled.py
----------------
Merges the two ACLED export CSVs, cleans, and outputs a single
acled_clean.parquet ready for build_signal.py.

Run from project root:
    python codes/backtest/combine_acled.py

Input files (relative to script):
    data/acled/ACLED Data_2022-12-31.csv   (2020-01-01 → 2022-12-31)
    data/acled/ACLED Data_2026-05-07.csv   (2023-01-01 → 2025-05-07)

Output:
    data/acled/acled_clean.parquet
"""

from pathlib import Path
import pandas as pd

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR  = Path(__file__).parent
DATA_DIR    = SCRIPT_DIR / "data" / "acled"
FILE_PRE    = DATA_DIR / "ACLED Data_2022-12-31.csv"
FILE_POST   = DATA_DIR / "ACLED Data_2026-05-07.csv"
OUTPUT_PATH = DATA_DIR / "acled_clean.parquet"

# ---------------------------------------------------------------------------
# Seed countries — must match eligible_markets.parquet contract countries.
# ACLED names on the left, normalised names on the right.
# ---------------------------------------------------------------------------
COUNTRY_NORMALISE = {
    "Iran":                 "Iran",
    "Iran, Islamic Republic of": "Iran",
    "Israel":               "Israel",
    "Russia":               "Russia",
    "Russian Federation":   "Russia",
    "Venezuela":            "Venezuela",
    "China":                "China",
    "Ukraine":              "Ukraine",
    "South Korea":          "South Korea",
    "Korea, Republic of":   "South Korea",
    "Syria":                "Syria",
    "Syrian Arab Republic": "Syria",
    "Pakistan":             "Pakistan",
    "Somalia":              "Somalia",
    "North Korea":          "North Korea",
    "Korea, Democratic People's Republic of": "North Korea",
    "Yemen":                "Yemen",
    "Taiwan":               "Taiwan",
    "Taiwan, Province of China": "Taiwan",
    "Colombia":             "Colombia",
    "Afghanistan":          "Afghanistan",
    "Mexico":               "Mexico",
}

SEED_COUNTRIES = set(COUNTRY_NORMALISE.values())

# ---------------------------------------------------------------------------
# Event type / sub-event filters
# ---------------------------------------------------------------------------
DROP_EVENT_TYPES = {"Strategic developments"}

DROP_SUB_EVENT_TYPES = {
    "Peaceful protest",
    "Change to group/activity",
    "Agreement",
    "Headquarters or base established",
    "Non-violent transfer of territory",
    "Disrupted weapons use",
    "Arrests",
    "Other",
}

# Columns to keep — everything build_signal.py needs, nothing else
KEEP_COLS = [
    "event_id_cnty",
    "event_date",
    "year",
    "event_type",
    "sub_event_type",
    "country",
    "fatalities",
    "disorder_type",
    "civilian_targeting",
]


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------
def load_raw() -> pd.DataFrame:
    print("Loading raw ACLED files...")

    dfs = []
    for path in [FILE_PRE, FILE_POST]:
        if not path.exists():
            raise FileNotFoundError(f"Missing: {path}")
        df = pd.read_csv(path, engine="python", on_bad_lines="skip")
        print(f"  {path.name}: {len(df):,} rows")
        dfs.append(df)

    combined = pd.concat(dfs, ignore_index=True)
    print(f"  Combined raw: {len(combined):,} rows\n")
    return combined


# ---------------------------------------------------------------------------
# Clean
# ---------------------------------------------------------------------------
def clean(df: pd.DataFrame) -> pd.DataFrame:
    print("Cleaning...")
    original = len(df)

    # 1. Normalise country names
    df["country"] = df["country"].map(COUNTRY_NORMALISE)

    # 2. Keep only seed countries (map returns NaN for unknowns)
    df = df[df["country"].notna()]
    print(f"  After country filter:        {len(df):,} rows  (dropped {original - len(df):,})")
    after_country = len(df)

    # 3. Drop unwanted event types
    df = df[~df["event_type"].isin(DROP_EVENT_TYPES)]
    print(f"  After event_type filter:     {len(df):,} rows  (dropped {after_country - len(df):,})")
    after_event = len(df)

    # 4. Drop unwanted sub-event types
    df = df[~df["sub_event_type"].isin(DROP_SUB_EVENT_TYPES)]
    print(f"  After sub_event_type filter: {len(df):,} rows  (dropped {after_event - len(df):,})")

    # 5. Parse dates
    df["event_date"] = pd.to_datetime(df["event_date"], errors="coerce")
    df = df[df["event_date"].notna()]

    # 6. Clean fatalities
    df["fatalities"] = pd.to_numeric(df["fatalities"], errors="coerce").fillna(0).astype(int)

    # 7. Deduplicate on event_id_cnty (in case files overlap at boundary dates)
    before_dedup = len(df)
    df = df.drop_duplicates(subset="event_id_cnty")
    print(f"  After dedup:                 {len(df):,} rows  (dropped {before_dedup - len(df):,} dupes)")

    # 8. Keep only needed columns
    df = df[[c for c in KEEP_COLS if c in df.columns]]

    # 9. Sort
    df = df.sort_values(["country", "event_date"]).reset_index(drop=True)

    print(f"\n  Final clean rows: {len(df):,}")
    return df


# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------
def validate(df: pd.DataFrame) -> None:
    print("\nValidation summary:")
    print(f"  Date range  : {df.event_date.min().date()} → {df.event_date.max().date()}")
    print(f"  Countries   : {sorted(df.country.unique())}")
    print(f"\n  Rows per country:")
    for country, count in df.country.value_counts().items():
        print(f"    {country:<25} {count:>8,}")

    print(f"\n  Event types:")
    for et, count in df.event_type.value_counts().items():
        print(f"    {et:<35} {count:>8,}")

    print(f"\n  Fatalities total : {df.fatalities.sum():,}")
    print(f"  Rows with fat>0  : {(df.fatalities > 0).sum():,}")

    # Coverage check — warn if any seed country has <500 rows
    print("\n  Coverage warnings:")
    warned = False
    for country in SEED_COUNTRIES:
        n = (df.country == country).sum()
        if n < 500:
            print(f"    WARNING: {country} has only {n} rows — low signal coverage")
            warned = True
    if not warned:
        print("    None — all countries have adequate coverage.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    print("=" * 60)
    print("PredictEdge — ACLED Combine & Clean")
    print("=" * 60 + "\n")

    df_raw = load_raw()
    df_clean = clean(df_raw)
    validate(df_clean)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df_clean.to_parquet(OUTPUT_PATH, index=False)
    size_mb = OUTPUT_PATH.stat().st_size / 1_048_576
    print(f"\nSaved → {OUTPUT_PATH}  ({size_mb:.1f} MB)")
    print("\nNext step: run build_signal.py")


if __name__ == "__main__":
    main()
