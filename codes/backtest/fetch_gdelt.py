"""
Phase 2 (Step 2.2–2.3): Pull GDELT v2 Events conflict data per country.

Replaces fetch_acled.py — no auth required. Drops fatality_sum (not
available in GDELT Events); build_signal.py must reweight proto-CII
accordingly (see NOTE at bottom).

Strategy:
  1. Fetch GDELT v2 master file list to get all 15-min chunk URLs.
  2. Filter to date range. Download each chunk (streaming, gzip), parse
     only the columns we need, filter to SEED_COUNTRIES, append to buffer.
  3. Save one CSV per country under data/gdelt/<country>.csv. Idempotent
     per month — already-processed months are skipped on re-run.

CAMEO code mapping used:
  battle_count  → EventRootCode in {18, 19, 20}   (Assault / Fight / Mass violence)
  protest_count → EventRootCode == 14              (Protest)

GDELT v2 Event columns (TSV, no header — positions are 0-indexed):
  0   GLOBALEVENTID
  1   SQLDATE           YYYYMMDD
  5   Actor1CountryCode ISO 3166 alpha-2 ... sometimes blank
  15  Actor2CountryCode
  28  EventRootCode     CAMEO root (2-digit string)
  53  ActionGeo_CountryCode  FIPS 10-4 country code (most reliable for geo)
  57  ActionGeo_Lat
  58  ActionGeo_Long

We use ActionGeo_CountryCode (col 53) for country matching since actor
fields are often blank for internal conflicts.

FIPS→ISO mapping is provided for the SEED_COUNTRIES below.
"""

import csv
import io
import os
import time
from collections import defaultdict
from datetime import datetime, date
from pathlib import Path

import pandas as pd
import requests

SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR / "data" / "gdelt"

MASTER_LIST_URL = "http://data.gdeltproject.org/gdeltv2/masterfilelist.txt"

# Date range matching eligible_markets.parquet (2022-01 to 2026-04)
DATE_FROM = date(2022, 1, 1)
DATE_TO = date(2026, 4, 30)

# Countries derived from eligible_markets.parquet (≥10 resolved geo contracts)
# Maps ISO country name → list of FIPS 10-4 codes GDELT uses in ActionGeo_CountryCode
SEED_COUNTRIES: dict[str, list[str]] = {
    "Iran":        ["IR"],
    "Israel":      ["IS"],
    "Russia":      ["RS"],
    "Venezuela":   ["VE"],
    "China":       ["CH"],
    "Ukraine":     ["UP"],
    "South Korea": ["KS"],
    "Syria":       ["SY"],
    "Pakistan":    ["PK"],
    "Somalia":     ["SO"],
    "North Korea": ["KN"],
    "Yemen":       ["YM"],
    "Taiwan":      ["TW"],
    "Colombia":    ["CO"],
    "Afghanistan": ["AF"],
    "Mexico":      ["MX"],
}

# Reverse lookup: FIPS code → country name
FIPS_TO_COUNTRY: dict[str, str] = {
    fips: country
    for country, codes in SEED_COUNTRIES.items()
    for fips in codes
}

# GDELT v2 column indices (0-based, TSV, no header)
COL_DATE     = 1   # SQLDATE YYYYMMDD
COL_ROOTCODE = 28  # EventRootCode (CAMEO)
COL_GEO_CC   = 53  # ActionGeo_CountryCode (FIPS 10-4)

# CAMEO root codes of interest
BATTLE_CODES  = {"18", "19", "20"}
PROTEST_CODES = {"14"}

# Batch size: download N chunk URLs before writing intermediate CSVs
BATCH_SIZE = 50

# Retry config
MAX_RETRIES = 3
RETRY_DELAY = 5  # seconds


# ---------------------------------------------------------------------------
# Master file list
# ---------------------------------------------------------------------------

def fetch_master_list() -> list[tuple[date, str]]:
    """
    Downloads and parses the GDELT v2 master file list.
    Returns list of (event_date, url) for export (events) files only,
    filtered to DATE_FROM–DATE_TO.
    """
    cache = DATA_DIR / "_master_list_cache.txt"
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Cache master list for 6 hours to avoid re-fetching on repeated runs
    if cache.exists():
        age_hours = (time.time() - cache.stat().st_mtime) / 3600
        if age_hours < 6:
            print(f"Master list: using cached copy ({cache.name}, {age_hours:.1f}h old).")
            raw = cache.read_text()
        else:
            raw = None
    else:
        raw = None

    if raw is None:
        print(f"Fetching GDELT v2 master file list...")
        resp = requests.get(MASTER_LIST_URL, timeout=60)
        resp.raise_for_status()
        raw = resp.text
        cache.write_text(raw)
        print(f"  Master list cached to {cache.name}")

    entries = []
    for line in raw.splitlines():
        parts = line.strip().split()
        if len(parts) < 3:
            continue
        url = parts[2]

        # We only want export (event) files, not GKG or mentions
        if ".export.CSV.zip" not in url:
            continue

        # Extract date from filename: YYYYMMDDHHMMSS.export.CSV.zip
        fname = url.split("/")[-1]
        date_str = fname[:8]
        try:
            chunk_date = date(int(date_str[:4]), int(date_str[4:6]), int(date_str[6:8]))
        except ValueError:
            continue

        if DATE_FROM <= chunk_date <= DATE_TO:
            entries.append((chunk_date, url))

    print(f"  {len(entries):,} chunks in range {DATE_FROM} → {DATE_TO}")
    return entries


# ---------------------------------------------------------------------------
# Per-chunk processing
# ---------------------------------------------------------------------------

def download_and_parse_chunk(url: str) -> dict[str, list[tuple[str, str, str]]]:
    """
    Downloads one 15-min GDELT v2 export zip, parses it in memory.
    Returns dict: fips_code → list of (date_str, root_code, fips_code)
    for rows matching SEED_COUNTRIES.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(url, timeout=60, stream=True)
            resp.raise_for_status()
            raw_bytes = resp.content
            break
        except Exception as exc:
            if attempt == MAX_RETRIES:
                raise
            print(f"    Retry {attempt}/{MAX_RETRIES} for {url.split('/')[-1]}: {exc}")
            time.sleep(RETRY_DELAY)

    import zipfile
    results: dict[str, list] = defaultdict(list)

    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        fname = zf.namelist()[0]
        with zf.open(fname) as f:
            text = io.TextIOWrapper(f, encoding="utf-8", errors="replace")
            reader = csv.reader(text, delimiter="\t")
            for row in reader:
                if len(row) <= COL_GEO_CC:
                    continue
                geo_cc = row[COL_GEO_CC].strip()
                if geo_cc not in FIPS_TO_COUNTRY:
                    continue
                root_code = row[COL_ROOTCODE].strip()
                if root_code not in BATTLE_CODES and root_code not in PROTEST_CODES:
                    continue
                date_str = row[COL_DATE].strip()
                results[geo_cc].append((date_str, root_code, geo_cc))

    return results


# ---------------------------------------------------------------------------
# Progress tracking (which months are done)
# ---------------------------------------------------------------------------

def load_progress() -> set[str]:
    """Returns set of 'YYYYMM' strings already fully processed."""
    progress_file = DATA_DIR / "_progress.txt"
    if progress_file.exists():
        return set(progress_file.read_text().splitlines())
    return set()


def save_progress(done_months: set[str]) -> None:
    progress_file = DATA_DIR / "_progress.txt"
    progress_file.write_text("\n".join(sorted(done_months)))


# ---------------------------------------------------------------------------
# Main fetch loop
# ---------------------------------------------------------------------------

def fetch_gdelt_events() -> None:
    """
    Downloads GDELT v2 export chunks for DATE_FROM–DATE_TO, filters to
    SEED_COUNTRIES, saves one CSV per country. Month-level idempotency:
    already-processed months are skipped on re-run.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    entries = fetch_master_list()

    if not entries:
        print("ERROR: No GDELT chunks found for the specified date range.")
        return

    # Group chunks by YYYYMM for progress tracking
    from itertools import groupby
    entries_by_month: dict[str, list[tuple[date, str]]] = defaultdict(list)
    for chunk_date, url in entries:
        ym = chunk_date.strftime("%Y%m")
        entries_by_month[ym].append((chunk_date, url))

    done_months = load_progress()
    pending_months = sorted(m for m in entries_by_month if m not in done_months)

    if not pending_months:
        print("All months already processed. Nothing to fetch.")
        _print_coverage_summary()
        return

    print(f"\n{len(done_months)} months done. {len(pending_months)} months to process.")
    print(f"Countries: {', '.join(SEED_COUNTRIES.keys())}\n")

    # Accumulators: country → list of row dicts
    accumulators: dict[str, list[dict]] = defaultdict(list)

    total_months = len(pending_months)
    for month_idx, ym in enumerate(pending_months):
        month_chunks = entries_by_month[ym]
        year = int(ym[:4])
        month = int(ym[4:])
        print(f"[{month_idx + 1}/{total_months}] Processing {ym} ({len(month_chunks)} chunks)...",
              flush=True)

        month_events = 0
        failed_chunks = 0

        for chunk_date, url in month_chunks:
            try:
                chunk_results = download_and_parse_chunk(url)
            except Exception as exc:
                failed_chunks += 1
                if failed_chunks <= 3:  # Only warn on first few failures
                    print(f"    Chunk failed: {url.split('/')[-1]}: {exc}")
                continue

            for fips, rows in chunk_results.items():
                country = FIPS_TO_COUNTRY[fips]
                for date_str, root_code, _ in rows:
                    accumulators[country].append({
                        "country": country,
                        "event_date": date_str,
                        "event_type": (
                            "Battles" if root_code in BATTLE_CODES else "Protests"
                        ),
                        "root_code": root_code,
                    })
                    month_events += 1

        print(f"  {month_events:,} relevant events ({failed_chunks} chunks failed)")

        # Flush accumulators to CSV every batch of months to avoid memory bloat
        if (month_idx + 1) % 3 == 0 or month_idx == total_months - 1:
            _flush_accumulators(accumulators)
            accumulators = defaultdict(list)

        done_months.add(ym)
        save_progress(done_months)

    print(f"\nGDELT fetch complete.")
    _print_coverage_summary()


def _flush_accumulators(accumulators: dict[str, list[dict]]) -> None:
    """Appends in-memory rows to per-country CSV files."""
    for country, rows in accumulators.items():
        if not rows:
            continue
        safe_name = country.lower().replace(" ", "_")
        output_path = DATA_DIR / f"{safe_name}.csv"
        df_new = pd.DataFrame(rows)
        if output_path.exists():
            df_new.to_csv(output_path, mode="a", index=False, header=False)
        else:
            df_new.to_csv(output_path, index=False)


def _print_coverage_summary() -> None:
    csv_files = list(DATA_DIR.glob("[!_]*.csv"))  # Exclude _progress and _master_list
    total_events = 0
    print("\nCoverage summary:")
    print(f"  {'Country':<20} {'Events':>10}")
    print(f"  {'-'*20}  {'-'*10}")
    for country in sorted(SEED_COUNTRIES.keys()):
        safe_name = country.lower().replace(" ", "_")
        path = DATA_DIR / f"{safe_name}.csv"
        if path.exists():
            n = max(0, sum(1 for _ in open(path)) - 1)
            total_events += n
            print(f"  {country:<20} {n:>10,}")
        else:
            print(f"  {country:<20} {'(no data)':>10}")
    print(f"  {'TOTAL':<20} {total_events:>10,}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("PredictEdge Phase 2 — GDELT v2 Event Fetch (ACLED substitute)")
    print("=" * 60)
    print(f"Date range : {DATE_FROM} → {DATE_TO}")
    print(f"Countries  : {len(SEED_COUNTRIES)}")
    print(f"Output dir : {DATA_DIR}")
    print()
    print("NOTE: GDELT Events has no fatality field. build_signal.py must")
    print("use battle_count + protest_count only in proto-CII (see comments")
    print("in that file). Document this substitution in gate1_report.md.\n")

    fetch_gdelt_events()


# ---------------------------------------------------------------------------
# NOTE FOR build_signal.py — proto-CII formula adjustment
# ---------------------------------------------------------------------------
#
# Original Phase 4.2 formula (ACLED-based):
#   raw_cii = fatality_sum * 1.0
#           + battle_count * 0.5
#           + protest_count * 0.25
#           + rolling_3m_fatalities * 0.3
#
# GDELT substitute formula (no fatalities):
#   raw_cii = battle_count * 1.0
#           + protest_count * 0.4
#           + rolling_3m_battles * 0.6
#
# Where rolling_3m_battles = 3-month rolling sum of battle_count.
# This preserves the intent of the formula while dropping the unavailable
# fatality terms. Document this deviation in gate1_report.md caveats.
# ---------------------------------------------------------------------------
