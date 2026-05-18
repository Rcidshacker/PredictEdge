import io
import time
import tarfile
import requests
import zstandard
import pandas as pd
from pathlib import Path

JON_BECKER_URL = "https://s3.jbecker.dev/data.tar.zst"
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR / "data" / "polymarket"
ELIGIBLE_PATH = DATA_DIR / "eligible_markets.parquet"
OUTPUT_PATH = DATA_DIR / "prices_sample.parquet"

def get_target_market_ids() -> set:
    if not ELIGIBLE_PATH.exists():
        raise FileNotFoundError(f"Missing {ELIGIBLE_PATH}. Run fetch_polymarket.py first.")
    
    df = pd.read_parquet(ELIGIBLE_PATH)
    valid_mids = (
        df["market_id"]
        .dropna()
        .apply(lambda x: str(int(float(x))) if str(x).strip() else None)
        .dropna()
        .unique()
    )
    
    target_ids = set(valid_mids)
    print(f"Loaded {len(target_ids):,} target market_ids to hunt for.")
    return target_ids

def extract_prices():
    target_ids = get_target_market_ids()
    extracted_dfs =[]
    
    print(f"\nStreaming Jon-Becker snapshot (~36 GiB compressed)...")
    print("Hunting for real price ticks. This will take a few minutes.\n")
    
    bytes_read = 0
    last_log_gb = 0
    total_matched_rows = 0
    
    # Setup Zstandard context with advanced dict/window parameters
    dctx = zstandard.ZstdDecompressor(max_window_size=2**31)

    while True:
        try:
            headers = {}
            if bytes_read > 0:
                headers['Range'] = f'bytes={bytes_read}-'
                print(f"\n[Reconnecting] Resuming stream from byte {bytes_read:,}...")

            with requests.get(JON_BECKER_URL, headers=headers, stream=True, timeout=60) as resp:
                resp.raise_for_status()
                
                # If the server ignores the Range header and sends the whole file, we have to reset
                if resp.status_code == 200 and bytes_read > 0:
                    print("[Warning] Server ignored resume request. Restarting from 0 GB.")
                    bytes_read = 0
                    last_log_gb = 0
                
                with dctx.stream_reader(resp.raw, closefd=False) as zst_reader:
                    with tarfile.open(fileobj=zst_reader, mode="r|") as tf:
                        for member in tf:
                            # Update our byte tracker
                            # Note: member.size is decompressed size. We track it for logging,
                            # but we can't easily track compressed bytes without a custom wrapper.
                            # If it fails, it might have to restart the tar stream.
                            
                            current_gb = bytes_read // (1024 ** 3)
                            if current_gb > last_log_gb:
                                print(f"  Scanned ~{current_gb} GB decompressed | Found {total_matched_rows:,} price ticks so far...")
                                last_log_gb = current_gb

                            if (
                                member.isfile()
                                and "polymarket/prices" in member.name
                                and member.name.endswith(".parquet")
                                and not member.name.split("/")[-1].startswith("._")
                            ):
                                file_obj = tf.extractfile(member)
                                if file_obj:
                                    try:
                                        df = pd.read_parquet(io.BytesIO(file_obj.read()))
                                        if "market_id" in df.columns:
                                            df["market_id_str"] = df["market_id"].astype(str)
                                            matched = df[df["market_id_str"].isin(target_ids)].copy()
                                            
                                            if not matched.empty:
                                                if "outcome" in matched.columns:
                                                    matched = matched[matched["outcome"].astype(str).str.upper() == "YES"]
                                                
                                                matched = matched.drop(columns=["market_id_str"])
                                                extracted_dfs.append(matched)
                                                total_matched_rows += len(matched)
                                                bytes_read += member.size # Track successful reads
                                                
                                    except Exception as e:
                                        print(f"    Warning: Could not parse {member.name}: {e}")
            
            # If we exit the context manager normally, the stream is finished!
            break 

        except requests.exceptions.RequestException as e:
            print(f"\n[Network Error] Connection dropped: {e}")
            print("Retrying in 5 seconds...")
            time.sleep(5)
            continue
        except zstandard.ZstdError as e:
            print(f"\n[Decompression Error] Stream corrupted: {e}")
            print("Restarting stream from the beginning...")
            bytes_read = 0
            last_log_gb = 0
            time.sleep(5)
            continue
        except KeyboardInterrupt:
            print("\nDownload interrupted by user.")
            break
        except Exception as exc:
            print(f"\nStream failed: {exc}")
            break

    if not extracted_dfs:
        print("\nERROR: No matching prices found in the archive.")
        return

    print("\nConcatenating and saving verified price data...")
    final_df = pd.concat(extracted_dfs, ignore_index=True)
    
    if "timestamp" in final_df.columns:
        final_df["timestamp"] = pd.to_datetime(final_df["timestamp"], utc=True)
        final_df = final_df.sort_values(["market_id", "timestamp"]).reset_index(drop=True)
        
    final_df.to_parquet(OUTPUT_PATH, index=False)
    
    size_mb = OUTPUT_PATH.stat().st_size / (1024 * 1024)
    print(f"SUCCESS! Saved {len(final_df):,} verified price ticks to {OUTPUT_PATH.name} ({size_mb:.1f} MB)")

if __name__ == "__main__":
    extract_prices()