"""
Phase 1: Polymarket data acquisition and scope check.

Two data sources:
  1. Jon-Becker snapshot (s3.jbecker.dev/data.tar.zst) — historical depth
  2. Polymarket Gamma API — recent closed markets with proper metadata

Set JB_SKIP_DOWNLOAD=1 to skip the 36 GiB Jon-Becker download and use
Gamma API only (faster for initial scope check).

Exits with code 1 if eligible count < 80 (scope failure).
"""

import json
import os
import sys
import tarfile
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd
import requests
import zstandard

from polymarket_apis.clients.gamma_client import PolymarketGammaClient

# --- Paths (relative to this script) ---
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR / "data"
POLY_DIR = DATA_DIR / "polymarket"
MARKETS_DIR = POLY_DIR / "markets"          # Jon-Becker parquet files land here
RECENT_DIR = POLY_DIR / "recent"            # Gamma API parquet files
ELIGIBLE_PATH = POLY_DIR / "eligible_markets.parquet"
RESULTS_DIR = SCRIPT_DIR / "results"

JON_BECKER_URL = "https://s3.jbecker.dev/data.tar.zst"
MINIMUM_CONTRACTS_REQUIRED = 80

# Tag slugs to query on the Gamma API (tried in order, deduplicated)
GEO_TAG_SLUGS = [
    "geopolitics",
    "politics",
    "world",
    "elections",
    "international",
    "middle-east",
    "europe",
    "asia",
]

# Keywords for geopolitical content detection (applied to question text)
_GEO_KEYWORDS = {
    "war", "conflict", "battle", "invad", "troops", "military", "missile",
    "nuclear", "ceasefire", "coup", "rebel", "terrorist", "sanction",
    "ukraine", "russia", "iran", "israel", "china", "taiwan", "syria",
    "venezuela", "myanmar", "ethiopia", "sudan", "somalia", "yemen",
    "pakistan", "afghanistan", "nato", "president", "prime minister",
    "election", "annex", "occupation", "withdraw",
}


# ---------------------------------------------------------------------------
# Step 1.2 — Jon-Becker snapshot download
# ---------------------------------------------------------------------------

def download_jon_becker_snapshot() -> int:
    """
    Stream-downloads data.tar.zst and extracts only polymarket/markets/*.parquet.
    Returns the number of parquet files extracted.
    Skips if markets/ already contains parquet files (idempotent).
    """
    MARKETS_DIR.mkdir(parents=True, exist_ok=True)

    existing = list(MARKETS_DIR.glob("*.parquet"))
    if existing:
        print(f"Jon-Becker: {len(existing)} parquet file(s) already in {MARKETS_DIR}. Skipping download.")
        return len(existing)

    print(f"Downloading Jon-Becker snapshot (~36 GiB compressed).")
    print(f"URL: {JON_BECKER_URL}")
    print("Streaming + selectively extracting polymarket/markets/ — all other data skipped.\n")

    extracted = 0
    bytes_read = 0
    last_log_gb = 0

    try:
        with requests.get(JON_BECKER_URL, stream=True, timeout=30) as resp:
            resp.raise_for_status()
            dctx = zstandard.ZstdDecompressor(max_window_size=2**31)
            with dctx.stream_reader(resp.raw, closefd=False) as zst_reader:
                with tarfile.open(fileobj=zst_reader, mode="r|") as tf:
                    for member in tf:
                        bytes_read += member.size
                        current_gb = bytes_read // (1024 ** 3)
                        if current_gb > last_log_gb:
                            print(f"  Processed ~{current_gb} GB decompressed, {extracted} market files extracted...")
                            last_log_gb = current_gb

                        if (
                            member.isfile()
                            and "polymarket/markets" in member.name
                            and member.name.endswith(".parquet")
                            and not member.name.split("/")[-1].startswith("._")
                        ):
                            # Extract flat into MARKETS_DIR
                            fname = Path(member.name).name
                            target = MARKETS_DIR / fname
                            file_obj = tf.extractfile(member)
                            if file_obj:
                                target.write_bytes(file_obj.read())
                                extracted += 1
                                print(f"  Extracted: {fname}")

    except KeyboardInterrupt:
        print("\nDownload interrupted by user.")
    except Exception as exc:
        print(f"\nJon-Becker download failed: {exc}")
        print("Continuing with Gamma API data only.")

    print(f"Jon-Becker: {extracted} market parquet file(s) extracted to {MARKETS_DIR}")
    return extracted


# ---------------------------------------------------------------------------
# Step 1.3 — Gamma API recent closed markets
# ---------------------------------------------------------------------------

def fetch_gamma_markets() -> int:
    """
    Fetches all closed geopolitical markets from the Gamma API across
    multiple tag slugs. Saves to RECENT_DIR/gamma_markets.parquet.
    Idempotent: skips if already fetched. Returns market count.
    """
    output_path = RECENT_DIR / "gamma_markets.parquet"

    if output_path.exists():
        n = len(pd.read_parquet(output_path))
        print(f"Gamma API: {n:,} markets already in {output_path}. Skipping re-fetch.")
        return n

    RECENT_DIR.mkdir(parents=True, exist_ok=True)
    client = PolymarketGammaClient()
    records: list[dict] = []
    seen: set[str] = set()

    for slug in GEO_TAG_SLUGS:
        print(f"Gamma API: fetching closed events with tag_slug='{slug}'...")
        try:
            events = client.get_all_events(closed=True, tag_slug=slug)
            print(f"  {len(events)} events returned.")
        except Exception as exc:
            print(f"  Warning: tag_slug='{slug}' failed: {exc}")
            continue

        for event in events:
            if not event.markets:
                continue
            for mkt in event.markets:
                cid = mkt.condition_id
                if not cid or cid in seen:
                    continue
                seen.add(cid)

                # Serialize outcome_prices to a JSON string for consistent storage
                op_raw = None
                if mkt.outcome_prices is not None:
                    op_raw = json.dumps(
                        [float(p) for p in mkt.outcome_prices]
                        if isinstance(mkt.outcome_prices, list)
                        else mkt.outcome_prices
                    )

                records.append({
                    "condition_id": cid,
                    "market_id": getattr(mkt, "id", getattr(mkt, "market_id", None)),
                    "question": mkt.question or "",
                    "outcomes": mkt.outcomes or "",
                    "outcome_prices_raw": op_raw,
                    "volume_num": mkt.volume_num or 0.0,
                    "end_date": mkt.end_date,
                    "closed": mkt.closed or False,
                    "category": mkt.category or event.category or "",
                    "source": "gamma_api",
                })

    if not records:
        print("Warning: Gamma API returned no markets.")
        return 0

    df = pd.DataFrame(records)
    df.to_parquet(output_path, index=False)
    print(f"Gamma API: {len(df):,} markets saved to {output_path}")
    return len(df)


# ---------------------------------------------------------------------------
# Step 1.4 — Eligibility filter
# ---------------------------------------------------------------------------

def _is_binary_yes_no(outcomes_str: str) -> bool:
    """True if outcomes JSON contains exactly two outcomes: Yes/No."""
    try:
        outcomes = json.loads(outcomes_str)
        if len(outcomes) != 2:
            return False
        a, b = str(outcomes[0]).strip().lower(), str(outcomes[1]).strip().lower()
        return a in {"yes", "1"} and b in {"no", "0"}
    except Exception:
        return False


def _infer_resolution(op_raw: str | None) -> tuple[bool | None, float | None]:
    """
    Returns (resolution, closing_prob).
    resolution=True → YES; False → NO; None → unresolved/void.
    closing_prob is the YES outcome price in [0, 1].
    """
    if not op_raw:
        return None, None
    try:
        prices = json.loads(op_raw) if isinstance(op_raw, str) else op_raw
        p_yes = float(prices[0])
        if p_yes > 0.95:
            return True, p_yes
        if p_yes < 0.05:
            return False, p_yes
        return None, p_yes
    except Exception:
        return None, None


def _is_geopolitical(question: str, category: str) -> bool:
    combined = (question + " " + category).lower()
    return any(kw in combined for kw in _GEO_KEYWORDS)


def build_eligible_universe() -> pd.DataFrame:
    """
    Loads all market data (Jon-Becker + Gamma API), applies the eligibility
    filter, saves eligible_markets.parquet, and returns the filtered DataFrame.

    Eligibility criteria (per the plan):
    - closed AND resolved (outcome price clearly at 0 or 1)
    - binary YES/NO outcomes
    - geopolitical content (keyword match on question/category)
    - volume > 0
    """
    frames: list[pd.DataFrame] = []

    # --- Jon-Becker parquet files ---
    jb_files = [f for f in MARKETS_DIR.glob("*.parquet") if not f.name.startswith("._")]
    if jb_files:
        con = duckdb.connect()
        # Exclude macOS metadata files (starting with ._) from DuckDB glob
        jb_pattern = str(MARKETS_DIR / "[!._]*.parquet").replace("\\", "/")
        total_jb = con.execute(f"SELECT COUNT(*) FROM read_parquet('{jb_pattern}')").fetchone()[0]
        con.close()
        print(f"Jon-Becker: {total_jb:,} total markets in parquet files.")

        for f in jb_files:
            df = pd.read_parquet(f)
            # Normalize column names to our common schema
            col_map = {}
            if "id" in df.columns and "market_id" not in df.columns:
                col_map["id"] = "market_id"
            if "outcome_prices" in df.columns:
                col_map["outcome_prices"] = "outcome_prices_raw"
            if "volume" in df.columns and "volume_num" not in df.columns:
                df["volume_num"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
            if col_map:
                df = df.rename(columns=col_map)
            if "category" not in df.columns:
                df["category"] = ""
            if "source" not in df.columns:
                df["source"] = "jon_becker"
            # Only keep closed markets
            if "closed" in df.columns:
                df = df[df["closed"] == True]
            keep = ["condition_id", "market_id", "question", "outcomes", "outcome_prices_raw",
                    "volume_num", "end_date", "category", "source"]
            keep = [c for c in keep if c in df.columns]
            frames.append(df[keep])

    # --- Gamma API parquet ---
    gamma_path = RECENT_DIR / "gamma_markets.parquet"
    if gamma_path.exists():
        df = pd.read_parquet(gamma_path)
        frames.append(df)
        print(f"Gamma API: {len(df):,} markets loaded.")

    if not frames:
        print("ERROR: No market data available. Run download steps first.")
        sys.exit(1)

    combined = pd.concat(frames, ignore_index=True)
    pre_dedup = len(combined)
    combined = combined.drop_duplicates(subset=["condition_id"], keep="last")
    print(f"\nCombined: {pre_dedup:,} → {len(combined):,} after dedup by condition_id.")

    # Apply eligibility filter row-by-row
    eligible_rows = []
    for _, row in combined.iterrows():
        q = str(row.get("question") or "")
        cat = str(row.get("category") or "")
        outcomes_str = str(row.get("outcomes") or "")

        if not _is_binary_yes_no(outcomes_str):
            continue
        if not _is_geopolitical(q, cat):
            continue

        resolution, closing_prob = _infer_resolution(row.get("outcome_prices_raw"))
        if resolution is None:
            continue  # Unresolved or void — exclude

        vol = float(row.get("volume_num") or 0)
        if vol <= 0:
            continue

        eligible_rows.append({
            "condition_id": row["condition_id"],
            "market_id": row.get("market_id"),
            "question": q,
            "resolution": resolution,
            "resolution_date": row.get("end_date"),
            "closing_prob": closing_prob,
            "volume": vol,
            "source": str(row.get("source") or "unknown"),
        })

    if not eligible_rows:
        return pd.DataFrame(columns=["condition_id", "question", "resolution",
                                     "resolution_date", "closing_prob", "volume", "source"])

    eligible_df = pd.DataFrame(eligible_rows)
    eligible_df["resolution_date"] = pd.to_datetime(
        eligible_df["resolution_date"], utc=True, errors="coerce"
    )
    eligible_df = eligible_df.dropna(subset=["resolution_date", "closing_prob"])
    eligible_df = eligible_df.sort_values("resolution_date").reset_index(drop=True)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    eligible_df.to_parquet(ELIGIBLE_PATH, index=False)
    print(f"Eligible markets saved → {ELIGIBLE_PATH}")
    return eligible_df


# ---------------------------------------------------------------------------
# Step 1.5 — Hard stop check
# ---------------------------------------------------------------------------

def hard_stop_check(eligible_df: pd.DataFrame) -> None:
    eligible_count = len(eligible_df)

    print(f"\n{'='*55}")
    print("STEP 1.5 — HARD STOP CHECK")
    print(f"{'='*55}")
    print(f"Eligible contracts:  {eligible_count:,}")
    print(f"Required minimum:    {MINIMUM_CONTRACTS_REQUIRED}")

    if eligible_count < MINIMUM_CONTRACTS_REQUIRED:
        msg = (
            f"HARD STOP: Only {eligible_count} eligible contracts found.\n"
            f"Required: {MINIMUM_CONTRACTS_REQUIRED}. Holdout would be below the 40-contract gate minimum.\n"
            "Action: Document the gap and do not proceed to Phase 2.\n"
            "See .docs/ROADMAP.md Gate 1 fail action."
        )
        print(f"\n{msg}")

        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        src_breakdown = ""
        if not eligible_df.empty and "source" in eligible_df.columns:
            for src, cnt in eligible_df["source"].value_counts().items():
                src_breakdown += f"- {src}: {cnt}\n"

        (RESULTS_DIR / "scope_failure.md").write_text(
            f"# Scope Failure Report\n\n"
            f"Generated: {datetime.now().isoformat()}\n\n"
            f"## Counts\n\n"
            f"| Metric | Value |\n|---|---|\n"
            f"| Eligible contracts | {eligible_count} |\n"
            f"| Required minimum | {MINIMUM_CONTRACTS_REQUIRED} |\n"
            f"| Gap | {MINIMUM_CONTRACTS_REQUIRED - eligible_count} |\n\n"
            f"## Source Breakdown\n\n{src_breakdown}\n"
            f"## Gap Analysis\n\n"
            "Contract universe is insufficient for Gate 1 (requires ≥40 holdout contracts from 80+ eligible).\n\n"
            "Recommended actions:\n"
            "1. Complete Jon-Becker snapshot download (unset JB_SKIP_DOWNLOAD) to add historical 2020–2022 contracts.\n"
            "2. Broaden tag_slug filter list in GEO_TAG_SLUGS.\n"
            "3. Review keyword list in _GEO_KEYWORDS for false negatives.\n"
        )
        print(f"Scope failure report → {RESULTS_DIR / 'scope_failure.md'}")
        raise SystemExit(1)

    print(f"\nScope check PASSED: {eligible_count:,} eligible contracts. Proceeding to Phase 2.")

    res_yes = eligible_df["resolution"].sum()
    res_no = eligible_df["resolution"].count() - res_yes
    date_min = eligible_df["resolution_date"].min()
    date_max = eligible_df["resolution_date"].max()
    print(f"\nBreakdown:")
    print(f"  Resolved YES: {int(res_yes)}")
    print(f"  Resolved NO:  {int(res_no)}")
    print(f"  Date range:   {date_min.date()} → {date_max.date()}")
    if "source" in eligible_df.columns:
        for src, cnt in eligible_df["source"].value_counts().items():
            print(f"  Source [{src}]: {cnt}")
    print()
    print("Sample questions:")
    for _, row in eligible_df.sample(min(5, len(eligible_df)), random_state=42).iterrows():
        print(f"  {'YES' if row['resolution'] else ' NO'} | {row['question'][:80]}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("PredictEdge Phase 0 — Step 1: Polymarket data acquisition")
    print("=" * 60)

    skip_jb = os.environ.get("JB_SKIP_DOWNLOAD", "0").strip() == "1"
    if skip_jb:
        print("JB_SKIP_DOWNLOAD=1: Skipping Jon-Becker download. Using Gamma API only.\n")
    else:
        download_jon_becker_snapshot()

    fetch_gamma_markets()

    print("\nBuilding eligible universe (filter: closed, binary, geopolitical, resolved)...")
    eligible_df = build_eligible_universe()
    print(f"Filtered eligible count: {len(eligible_df):,}")

    hard_stop_check(eligible_df)


if __name__ == "__main__":
    main()
