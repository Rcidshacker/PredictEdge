import pandas as pd
from pathlib import Path

# The paths you provided
FILE_PATHS =[
    r"C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\codes\backtest\data\polymarket\recent\gamma_markets.parquet",
    r"C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\codes\backtest\data\polymarket\eligible_markets.parquet",
    r"C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\codes\backtest\data\polymarket\prices_sample.parquet",
    r"C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\codes\backtest\data\acled\acled_clean.parquet",
    r"C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\codes\backtest\data\acled\signal_monthly.parquet",
    r"C:\Users\Lenovo\Desktop\Code\2026\PredictEdge\codes\backtest\data\aligned_contracts.parquet"
]

OUTPUT_FILE = "dataset_summary.md"

def main():
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("# Dataset Inspection Summary\n\n")
        
        for path_str in FILE_PATHS:
            path = Path(path_str)
            f.write(f"## File: `{path.name}`\n")
            
            if not path.exists():
                f.write("**Status:** ❌ File not found at specified path.\n\n")
                continue
                
            try:
                df = pd.read_parquet(path)
                f.write(f"- **Shape:** {df.shape[0]:,} rows, {df.shape[1]} columns\n\n")
                
                # Column info and missing values
                f.write("### Columns & Missing Values\n")
                f.write("| Column | Dtype | Missing Values | % Missing |\n")
                f.write("|---|---|---|---|\n")
                for col in df.columns:
                    missing = df[col].isna().sum()
                    pct = (missing / len(df)) * 100
                    f.write(f"| `{col}` | {df[col].dtype} | {missing:,} | {pct:.1f}% |\n")
                
                # Sample data
                f.write("\n### First 3 Rows\n")
                # Truncate long strings for markdown readability
                sample_df = df.head(3).copy()
                for col in sample_df.select_dtypes(include=['object', 'string']).columns:
                    sample_df[col] = sample_df[col].astype(str).apply(lambda x: x[:50] + '...' if len(x) > 50 else x)
                
                f.write(sample_df.to_markdown(index=False))
                f.write("\n\n---\n\n")
                
            except Exception as e:
                f.write(f"**Error reading file:** {e}\n\n")

    print(f"Done! Please open '{OUTPUT_FILE}' and paste its contents to Claude.")

if __name__ == "__main__":
    main()