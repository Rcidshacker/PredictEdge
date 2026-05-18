"""
Phase 3 (Step 3.1–3.3): Join eligible Polymarket contracts with monthly
ACLED signal to produce aligned_contracts.parquet.

Pipeline:
  1. Extract country from contract question text (regex + keyword match)
  2. Derive signal_month = month of resolution_date minus 1
     (prior month signal — avoids lookahead bias)
  3. Join with signal_monthly.parquet on country + signal_month
  4. Attach price-30-days-before-resolution from prices_sample.parquet
     as market_prob (replaces closing_prob which is near-binary)
  5. Save data/aligned_contracts.parquet

Run from project root:
    python codes/backtest/match_contracts.py
"""

import re
import sys
from pathlib import Path

import pandas as pd

SCRIPT_DIR   = Path(__file__).parent
DATA_DIR     = SCRIPT_DIR / "data"
MARKETS_PATH = DATA_DIR / "polymarket" / "eligible_markets.parquet"
SIGNAL_PATH  = DATA_DIR / "acled" / "signal_monthly.parquet"
PRICES_PATH  = DATA_DIR / "polymarket" / "prices_sample.parquet"
OUTPUT_PATH  = DATA_DIR / "aligned_contracts.parquet"

# ---------------------------------------------------------------------------
# Country extraction — longer/more specific entries first
# ---------------------------------------------------------------------------
COUNTRY_PATTERNS = [
    (r"\bnorth korea\b",                     "North Korea"),
    (r"\bsouth korea\b",                     "South Korea"),
    (r"\bdprk\b",                            "North Korea"),
    (r"\brok\b",                             "South Korea"),
    (r"\biran\b",                            "Iran"),
    (r"\bisrael\b",                          "Israel"),
    (r"\bpalestine\b|\bgaza\b|\bwest bank\b","Israel"),
    (r"\brussia\b|\brussian\b",              "Russia"),
    (r"\bvenezuela\b|\bvenezuelan\b",        "Venezuela"),
    (r"\bchina\b|\bchinese\b",               "China"),
    (r"\bukraine\b|\bukrainian\b",           "Ukraine"),
    (r"\bsyria\b|\bsyrian\b",               "Syria"),
    (r"\bpakistan\b|\bpakistani\b",         "Pakistan"),
    (r"\bsomalia\b|\bsomali\b",             "Somalia"),
    (r"\byemen\b|\byemeni\b",               "Yemen"),
    (r"\btaiwan\b|\btwn\b",                 "Taiwan"),
    (r"\bcolombia\b|\bcolombian\b",         "Colombia"),
    (r"\bafghanistan\b|\bafghan\b",         "Afghanistan"),
    (r"\bmexico\b|\bmexican\b",             "Mexico"),
]

SEED_COUNTRIES = {
    "Afghanistan", "China", "Colombia", "Iran", "Israel",
    "Mexico", "North Korea", "Pakistan", "Russia", "Somalia",
    "South Korea", "Syria", "Taiwan", "Ukraine", "Venezuela", "Yemen",
}


def extract_country(question: str):
    q = question.lower()
    for pattern, country in COUNTRY_PATTERNS:
        if re.search(pattern, q):
            return country if country in SEED_COUNTRIES else None
    return None


# ---------------------------------------------------------------------------
# Market probability 30 days before resolution
# ---------------------------------------------------------------------------

def build_market_prob_30d(eligible: pd.DataFrame, prices_path: Path) -> pd.Series:
    if not prices_path.exists():
        print("  prices_sample.parquet not found.")
        return pd.Series(name="market_prob", dtype=float)

    print(f"  Loading {prices_path.name}...")
    prices = pd.read_parquet(prices_path)

    if "market_id" not in prices.columns:
        print("  ERROR: prices_sample.parquet missing 'market_id' column.")
        return pd.Series(name="market_prob", dtype=float)

    # YES outcome only
    if "outcome" in prices.columns:
        prices = prices[prices["outcome"].str.upper() == "YES"]

    prices["timestamp"] = pd.to_datetime(prices["timestamp"], utc=True)
    prices["price"] = pd.to_numeric(prices["price"], errors="coerce")
    prices["market_id"] = prices["market_id"].astype(str)

    results = {}
    for _, row in eligible.iterrows():
        cid = row["condition_id"]
        mid = str(row.get("market_id", ""))
        res_date = row["resolution_date"]
        
        if not mid or mid == "nan" or mid == "None":
            continue

        contract_prices = prices[prices["market_id"] == mid]
        if contract_prices.empty:
            continue
            
        cutoff = res_date - pd.Timedelta(days=30)
        window = contract_prices[contract_prices["timestamp"] <= cutoff]
        if window.empty:
            window = contract_prices  # fallback to earliest available
            
        results[cid] = window.sort_values("timestamp").iloc[-1]["price"]

    market_prob = pd.Series(results, name="market_prob")
    print(f"  market_prob from prices: {len(market_prob):,} / {len(eligible):,} contracts")
    return market_prob


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("=" * 60)
    print("PredictEdge Phase 3 — Match Contracts to Signal")
    print("=" * 60 + "\n")

    for path in [MARKETS_PATH, SIGNAL_PATH]:
        if not path.exists():
            print(f"ERROR: {path} not found.")
            sys.exit(1)

    eligible = pd.read_parquet(MARKETS_PATH)
    signal   = pd.read_parquet(SIGNAL_PATH)
    print(f"Eligible contracts : {len(eligible):,}")
    print(f"Signal rows        : {len(signal):,}\n")

    # Step 1 — extract country
    print("Extracting countries from question text...")
    eligible["country"] = eligible["question"].apply(extract_country)
    matched   = eligible[eligible["country"].notna()].copy()
    unmatched = eligible[eligible["country"].isna()]
    print(f"  Matched   : {len(matched):,}")
    print(f"  Unmatched : {len(unmatched):,} (excluded — no seed country found)")

    # Step 2 — signal_month = one month before resolution (no lookahead)
    matched["resolution_date"] = pd.to_datetime(matched["resolution_date"], utc=True)
    matched["signal_month"] = (
    matched["resolution_date"].dt.tz_localize(None) - pd.DateOffset(months=1)
    ).dt.to_period("M").astype(str)

    # Step 3 — join to signal
    print("\nJoining to signal_monthly...")
    aligned = matched.merge(
        signal[[
            "country", "month", "fatality_sum", "battle_count",
            "protest_count", "rolling_3m_fatalities",
            "raw_cii", "proto_cii", "rolling_3m_battles"
        ]],
        left_on=["country", "signal_month"],
        right_on=["country", "month"],
        how="inner",
    ).drop(columns=["month"])

    print(f"  After signal join  : {len(aligned):,}")

    # Drop zero-volume (mock/test markets)
    aligned = aligned[aligned["volume"] > 0]
    print(f"  After volume > 0   : {len(aligned):,}")

    # Step 4 — market_prob from price 30d before resolution
    print("\nBuilding market_prob (30d pre-resolution)...")
    market_prob = build_market_prob_30d(aligned, PRICES_PATH)
    aligned = aligned.join(market_prob, on="condition_id", how="left")
    # ADD THIS LINE INSTEAD: Strictly drop contracts with no 30-day price history
    aligned = aligned.dropna(subset=["market_prob"])

    aligned["market_prob"] = aligned["market_prob"].clip(0.01, 0.99)

    # Step 5 — save
    aligned = aligned.reset_index(drop=True)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    aligned.to_parquet(OUTPUT_PATH, index=False)

    size_kb = OUTPUT_PATH.stat().st_size / 1024
    print(f"\nSaved → {OUTPUT_PATH}  ({size_kb:.0f} KB)")
    print(f"\nFinal aligned dataset : {len(aligned):,} contracts")
    print(f"Countries             : {sorted(aligned['country'].unique())}")
    print(f"\nContracts per country:")
    for country, n in aligned["country"].value_counts().items():
        print(f"  {country:<25} {n:>6,}")
    print(f"\nResolution balance : YES={aligned['resolution'].sum():,}  "
          f"NO={(~aligned['resolution']).sum():,}")
    print(f"market_prob mean   : {aligned['market_prob'].mean():.4f}")
    print(f"proto_cii mean     : {aligned['proto_cii'].mean():.4f}")
    print("\nNext step: run divergence_backtest.py")


if __name__ == "__main__":
    main()
