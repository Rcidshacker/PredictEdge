"""
Phase 3 (Step 3.1–3.3): Join eligible Polymarket contracts with monthly
ACLED signal to produce aligned_contracts.parquet.

Pipeline:
  1. Extract country from contract question text (regex + keyword match)
  2. Derive signal_month = month of resolution_date minus 1
     (prior month signal — avoids lookahead bias)
  3. Join with signal_monthly.parquet on country + signal_month
  4. Attach price-30-days-before-resolution from prices_sample.parquet
     as market_prob. Contracts WITHOUT genuine 30d pre-resolution prices
     are tagged is_genuine_prob=False (NOT dropped — caller decides).
  5. Save data/aligned_contracts.parquet with attrition breakdown logged.

Run from project root:
    python codes/backtest/match_contracts.py
"""

import re
import sys
from pathlib import Path
from dataclasses import dataclass, field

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

ACLED_DATE_START = "2020-01-01"


@dataclass
class AttritionLog:
    total_eligible: int = 0
    drop_no_country: int = 0
    drop_pre_acled: int = 0       # resolution_date < ACLED start
    drop_no_signal: int = 0       # country+month not in signal_monthly
    drop_zero_volume: int = 0
    drop_no_price_data: int = 0   # no rows at all in prices_sample for this market
    drop_no_genuine_30d: int = 0  # price data exists but NONE 30d before resolution
    final_genuine: int = 0        # has real 30d pre-resolution price
    final_fallback: int = 0       # has price but only post-cutoff (contaminated)
    examples_no_country: list = field(default_factory=list)
    examples_pre_acled: list = field(default_factory=list)
    examples_no_signal: list = field(default_factory=list)

    def print_report(self) -> None:
        sep = "=" * 62
        n = self.total_eligible

        def fmt(x: int) -> str:
            x = max(x, 0)
            pct = 100 * x / n if n else 0
            return f"{x:>7,}  ({pct:5.1f}%)"

        survived = max(self.final_genuine + self.final_fallback, 0)
        print(f"\n{sep}")
        print("ATTRITION BREAKDOWN — match_contracts.py")
        print(sep)
        print(f"  Total eligible contracts              : {n:,}")
        print(f"  Step 1 — no country match             : {fmt(self.drop_no_country)}")
        print(f"  Step 2 — pre-ACLED date               : {fmt(self.drop_pre_acled)}")
        print(f"  Step 3 — no ACLED signal coverage     : {fmt(self.drop_no_signal)}")
        print(f"  Step 3 — zero volume                  : {fmt(self.drop_zero_volume)}")
        print(f"  ─────────────────────────────────────────────────────────────")
        print(f"  Survived to final aligned dataset     : {fmt(survived)}")
        print(f"    of which → genuine 30d market price : {fmt(self.final_genuine)}")
        print(f"    of which → closing_prob fallback    : {fmt(self.final_fallback)}")
        print(sep)

        if self.examples_no_country:
            print("\nSample questions dropped (no country):")
            for q in self.examples_no_country[:5]:
                print(f"  → {q[:90]}")
        if self.examples_pre_acled:
            print("\nSample questions dropped (pre-ACLED):")
            for item in self.examples_pre_acled[:3]:
                print(f"  → {item}")
        if self.examples_no_signal:
            print("\nSample (country, signal_month) dropped (no signal):")
            for item in self.examples_no_signal[:5]:
                print(f"  → {item}")


def extract_country(question: str):
    q = question.lower()
    for pattern, country in COUNTRY_PATTERNS:
        if re.search(pattern, q):
            return country if country in SEED_COUNTRIES else None
    return None


def last_complete_month_before(d) -> str:
    """Returns YYYY-MM of the last fully completed calendar month before date d."""
    import calendar
    year, month = d.year, d.month
    month -= 1
    if month == 0:
        month = 12
        year -= 1
    return f"{year}-{month:02d}"


# ---------------------------------------------------------------------------
# Market probability 30 days before resolution — FIXED: no fallback
# ---------------------------------------------------------------------------

def build_market_prob_30d(
    eligible: pd.DataFrame,
    prices_path: Path,
    log: "AttritionLog",
) -> tuple[pd.Series, pd.Series]:
    """
    Returns two Series indexed by condition_id:
      market_prob      — the price value (genuine OR fallback)
      is_genuine_prob  — True if the price is genuinely ≥30d before resolution

    CRITICAL FIX: no longer silently uses closing price as fallback.
    Instead, is_genuine_prob=False tags contaminated rows so the caller
    (and the backtest) can explicitly exclude them.
    """
    empty_prob = pd.Series(name="market_prob", dtype=float)
    empty_flag = pd.Series(name="is_genuine_prob", dtype=bool)

    if not prices_path.exists():
        print("  prices_sample.parquet not found — all market_prob will be NaN.")
        return empty_prob, empty_flag

    print(f"  Loading {prices_path.name}...")
    prices = pd.read_parquet(prices_path)

    if "market_id" not in prices.columns:
        print("  ERROR: prices_sample.parquet missing 'market_id' column.")
        return empty_prob, empty_flag

    if "outcome" in prices.columns:
        prices = prices[prices["outcome"].astype(str).str.upper() == "YES"]

    prices["timestamp"] = pd.to_datetime(prices["timestamp"], utc=True, errors="coerce")
    prices["price"]     = pd.to_numeric(prices["price"], errors="coerce")
    prices["market_id"] = prices["market_id"].astype(str)
    prices_mid_set      = set(prices["market_id"].unique())

    prob_results    = {}
    genuine_results = {}

    for _, row in eligible.iterrows():
        cid      = row["condition_id"]
        mid      = str(row.get("market_id", ""))
        res_date = row["resolution_date"]

        if not mid or mid.lower() in ("nan", "none", ""):
            continue

        if mid not in prices_mid_set:
            continue

        contract_prices = prices[prices["market_id"] == mid]
        if contract_prices.empty:
            continue

        cutoff = res_date - pd.Timedelta(days=30)
        pre30  = contract_prices[contract_prices["timestamp"] <= cutoff]

        if pre30.empty:
            # FIXED: use fallback value but tag it explicitly — do NOT silently treat as genuine
            fallback_price = contract_prices.sort_values("timestamp").iloc[-1]["price"]
            prob_results[cid]    = fallback_price
            genuine_results[cid] = False
            log.final_fallback += 1
        else:
            genuine_price = pre30.sort_values("timestamp").iloc[-1]["price"]
            prob_results[cid]    = genuine_price
            genuine_results[cid] = True
            log.final_genuine += 1

    market_prob     = pd.Series(prob_results, name="market_prob")
    is_genuine_prob = pd.Series(genuine_results, name="is_genuine_prob")

    print(f"  market_prob from prices  : {len(market_prob):,} / {len(eligible):,} contracts")
    print(f"    genuine 30d price      : {log.final_genuine:,}")
    print(f"    fallback (contaminated): {log.final_fallback:,}")
    return market_prob, is_genuine_prob


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("=" * 62)
    print("PredictEdge Phase 3 — Match Contracts to Signal")
    print("=" * 62 + "\n")

    for path in [MARKETS_PATH, SIGNAL_PATH]:
        if not path.exists():
            print(f"ERROR: {path} not found.")
            sys.exit(1)

    eligible = pd.read_parquet(MARKETS_PATH)
    signal   = pd.read_parquet(SIGNAL_PATH)

    log = AttritionLog(total_eligible=len(eligible))

    print(f"Eligible contracts : {len(eligible):,}")
    print(f"Signal rows        : {len(signal):,}")
    print(f"Signal months      : {signal['month'].min()} → {signal['month'].max()}")
    print(f"ACLED date floor   : {ACLED_DATE_START}\n")

    # Step 1 — country extraction
    print("Step 1 — Extracting countries from question text...")
    eligible["country"] = eligible["question"].apply(extract_country)
    has_country   = eligible["country"].notna()
    matched       = eligible[has_country].copy()
    dropped_cntry = eligible[~has_country]

    log.drop_no_country = len(dropped_cntry)
    log.examples_no_country = dropped_cntry["question"].head(10).tolist()

    print(f"  With country    : {len(matched):,}")
    print(f"  No country      : {len(dropped_cntry):,}")

    # Step 2 — temporal filter (resolution must be within ACLED coverage)
    matched["resolution_date"] = pd.to_datetime(matched["resolution_date"], utc=True)
    acled_floor = pd.Timestamp(ACLED_DATE_START, tz="UTC")
    pre_acled   = matched["resolution_date"] < acled_floor
    log.drop_pre_acled = pre_acled.sum()
    log.examples_pre_acled = [
        f"{row['question'][:60]} | resolved {row['resolution_date'].date()}"
        for _, row in matched[pre_acled].head(3).iterrows()
    ]
    matched = matched[~pre_acled].copy()
    print(f"\nStep 2 — Temporal filter (resolution >= {ACLED_DATE_START}):")
    print(f"  Dropped pre-ACLED: {log.drop_pre_acled:,}")
    print(f"  Remaining        : {len(matched):,}")

    # signal_month = last fully completed calendar month before resolution
    matched["signal_month"] = matched["resolution_date"].apply(
        lambda d: last_complete_month_before(d.date())
    )

    # Step 3 — join to signal_monthly
    print("\nStep 3 — Joining to signal_monthly...")
    before_join = len(matched)
    aligned = matched.merge(
        signal[[
            "country", "month", "fatality_sum", "battle_count",
            "protest_count", "rolling_3m_fatalities",
            "raw_cii", "proto_cii", "rolling_3m_battles",
        ]],
        left_on=["country", "signal_month"],
        right_on=["country", "month"],
        how="inner",
    ).drop(columns=["month"])

    log.drop_no_signal = before_join - len(aligned)

    # Diagnose signal gap: which (country, signal_month) combos failed?
    merged_keys = set(zip(aligned["country"], aligned["signal_month"]))
    signal_keys = set(zip(signal["country"], signal["month"]))
    failed_keys = set(zip(matched["country"], matched["signal_month"])) - signal_keys
    log.examples_no_signal = [f"{c} | {m}" for c, m in list(sorted(failed_keys))[:10]]

    print(f"  Before join : {before_join:,}")
    print(f"  After join  : {len(aligned):,}")
    print(f"  Dropped (no signal coverage): {log.drop_no_signal:,}")

    # Step 3b — zero volume filter
    before_vol = len(aligned)
    aligned    = aligned[aligned["volume"] > 0]
    log.drop_zero_volume = before_vol - len(aligned)
    print(f"  After volume > 0: {len(aligned):,}  (dropped {log.drop_zero_volume:,} zero-vol)")

    # Step 4 — market_prob (with contamination tagging, no silent fallback)
    print("\nStep 4 — Building market_prob (30d pre-resolution)...")
    market_prob, is_genuine = build_market_prob_30d(aligned, PRICES_PATH, log)
    aligned = aligned.join(market_prob, on="condition_id", how="left")
    aligned = aligned.join(is_genuine, on="condition_id", how="left")

    # Contracts with NO price data at all → market_prob is NaN.
    # Fall back to closing_prob and mark as contaminated.
    no_price = aligned["market_prob"].isna()
    aligned.loc[no_price, "market_prob"]     = aligned.loc[no_price, "closing_prob"]
    aligned.loc[no_price, "is_genuine_prob"] = False
    aligned["is_genuine_prob"] = aligned["is_genuine_prob"].fillna(False).astype(bool)

    aligned["market_prob"] = aligned["market_prob"].clip(0.01, 0.99)

    # Step 5 — save
    aligned = aligned.reset_index(drop=True)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    aligned.to_parquet(OUTPUT_PATH, index=False)

    size_kb = OUTPUT_PATH.stat().st_size / 1024
    print(f"\nSaved → {OUTPUT_PATH}  ({size_kb:.0f} KB)")

    # Final summary (compute from data, do not use accumulated log counters)
    log.final_genuine  = int(aligned["is_genuine_prob"].sum())
    log.final_fallback = int((~aligned["is_genuine_prob"]).sum())
    log.print_report()

    print(f"\nFinal aligned dataset : {len(aligned):,} contracts")
    print(f"  of which genuine 30d: {aligned['is_genuine_prob'].sum():,}")
    print(f"  of which fallback   : {(~aligned['is_genuine_prob']).sum():,}")
    print(f"\nCountries             : {sorted(aligned['country'].unique())}")
    print(f"\nContracts per country:")
    for country, n in aligned["country"].value_counts().items():
        print(f"  {country:<25} {n:>6,}")
    print(f"\nResolution balance : YES={aligned['resolution'].sum():,}  "
          f"NO={(~aligned['resolution']).sum():,}")
    print(f"market_prob mean   : {aligned['market_prob'].mean():.4f}")
    print(f"proto_cii mean     : {aligned['proto_cii'].mean():.4f}")
    print(f"\nGenuine market_prob stats (N={aligned['is_genuine_prob'].sum()}):")
    genuine_df = aligned[aligned["is_genuine_prob"]]
    if not genuine_df.empty:
        print(f"  min={genuine_df['market_prob'].min():.4f}  "
              f"median={genuine_df['market_prob'].median():.4f}  "
              f"max={genuine_df['market_prob'].max():.4f}")
    print("\nNext step: run divergence_backtest.py")


if __name__ == "__main__":
    main()
