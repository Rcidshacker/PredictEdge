import pandas as pd

eligible_path = r"codes\backtest\data\polymarket\eligible_markets.parquet"
prices_path = r"codes\backtest\data\polymarket\prices_sample.parquet"

try:
    eligible = pd.read_parquet(eligible_path)
    prices = pd.read_parquet(prices_path)
    
    print("\n--- ELIGIBLE MARKETS (condition_id) ---")
    print(eligible['condition_id'].head(3).tolist())
    
    print("\n--- PRICES SAMPLE (market_id) ---")
    print(prices['market_id'].head(3).tolist())
    
except Exception as e:
    print(f"Error: {e}")