"""
Phase 2 (Step 2.2–2.3): Pull ACLED conflict event data per country.

Requires .env with ACLED_EMAIL and ACLED_PASSWORD (myACLED account password).
Register free at https://developer.acleddata.com

Auth: OAuth password grant → Bearer token (valid 24 h, fetched fresh each run).
Pagination: offset param, 5000 rows per page, until fewer rows come back.
Saves one CSV per country under data/acled/<country>.csv. Idempotent.
"""

import os
import sys
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR / "data" / "acled"

TOKEN_URL = "https://acleddata.com/oauth/token"
API_URL = "https://acleddata.com/api/acled/read"

# Countries with ≥10 resolved geopolitical contracts in eligible_markets.parquet.
# Derived from actual Polymarket data — ordered by contract count descending.
SEED_COUNTRIES = [
    "Iran",
    "Israel",
    "Russia",
    "Venezuela",
    "China",
    "Ukraine",
    "South Korea",
    "Syria",
    "Pakistan",
    "Somalia",
    "North Korea",
    "Yemen",
    "Taiwan",
    "Colombia",
    "Afghanistan",
    "Mexico",
]

LIMIT = 5000
FIELDS = "country|event_date|event_type|sub_event_type|fatalities"
DATE_RANGE = "2020-01-01|2026-12-31"


def get_token(email: str, password: str) -> str:
    """Exchange credentials for a Bearer token (valid 24 h)."""
    resp = requests.post(
        TOKEN_URL,
        data={
            "username": email,
            "password": password,
            "grant_type": "password",
            "client_id": "acled",
            "scope": "authenticated",
        },
        timeout=30,
    )
    resp.raise_for_status()
    token = resp.json().get("access_token")
    if not token:
        raise RuntimeError(f"No access_token in response: {resp.text}")
    return token


def fetch_country(token: str, country: str) -> None:
    """
    Fetch all ACLED events for one country (2020–2026).
    Paginates via offset until fewer than LIMIT rows come back.
    Saves to data/acled/<country>.csv. Idempotent.
    """
    safe_name = country.lower().replace(" ", "_")
    output_path = DATA_DIR / f"{safe_name}.csv"

    if output_path.exists():
        n = sum(1 for _ in open(output_path)) - 1
        print(f"  {country}: {n:,} events already in {output_path.name}. Skipping.")
        return

    print(f"  {country}: fetching (2020–2026)...", flush=True)
    all_rows: list[dict] = []
    offset = 0
    headers = {"Authorization": f"Bearer {token}"}

    while True:
        params = {
            "country": country,
            "event_date": DATE_RANGE,
            "event_date_where": "BETWEEN",
            "fields": FIELDS,
            "limit": LIMIT,
            "offset": offset,
        }

        try:
            resp = requests.get(API_URL, params=params, headers=headers, timeout=60)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            print(f"    Warning: {country} offset={offset} failed: {exc}")
            break

        if not payload.get("success"):
            print(f"    Warning: {country} offset={offset} — API error: {payload.get('error', payload)}")
            break

        rows = payload.get("data", [])
        if not rows:
            break

        all_rows.extend(rows)

        if len(rows) < LIMIT:
            break
        offset += LIMIT

    if not all_rows:
        print(f"    {country}: no data returned (may not be covered by ACLED).")
        pd.DataFrame(columns=["country", "event_date", "event_type", "sub_event_type", "fatalities"]).to_csv(output_path, index=False)
        return

    df = pd.DataFrame(all_rows)
    df.to_csv(output_path, index=False)
    print(f"    {country}: {len(df):,} events saved.")


def main() -> None:
    load_dotenv()

    email = os.environ.get("ACLED_EMAIL")
    password = os.environ.get("ACLED_PASSWORD")

    if not email or not password:
        print("ERROR: ACLED_EMAIL and ACLED_PASSWORD must be set in .env")
        print("Register at https://developer.acleddata.com (free researcher account).")
        sys.exit(1)

    print("Authenticating with ACLED...", flush=True)
    try:
        token = get_token(email, password)
    except Exception as exc:
        print(f"ERROR: Could not obtain ACLED token: {exc}")
        sys.exit(1)
    print("  Token obtained.\n")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Fetching ACLED data for {len(SEED_COUNTRIES)} countries (2020–2026)...")
    print("Note: High-conflict countries (Russia, Ukraine, Syria) may take a few minutes.\n")

    for country in SEED_COUNTRIES:
        fetch_country(token, country)

    csv_files = list(DATA_DIR.glob("*.csv"))
    non_empty = [f for f in csv_files if f.stat().st_size > 100]
    print(f"\nDone. {len(non_empty)}/{len(SEED_COUNTRIES)} countries with data in {DATA_DIR}")

    if len(non_empty) < len(SEED_COUNTRIES):
        missing = set(SEED_COUNTRIES) - {
            f.stem.replace("_", " ").title() for f in non_empty
        }
        print(f"Coverage gaps (no ACLED data): {sorted(missing)}")
        print("These countries will be excluded from the backtest — document in gate1_report.md")


if __name__ == "__main__":
    main()
