# Dataset Inspection Summary

## File: `gamma_markets.parquet`
- **Shape:** 34,624 rows, 9 columns

### Columns & Missing Values
| Column | Dtype | Missing Values | % Missing |
|---|---|---|---|
| `condition_id` | str | 0 | 0.0% |
| `question` | str | 0 | 0.0% |
| `outcomes` | str | 0 | 0.0% |
| `outcome_prices_raw` | str | 197 | 0.6% |
| `volume_num` | float64 | 0 | 0.0% |
| `end_date` | datetime64[us, UTC] | 665 | 1.9% |
| `closed` | bool | 0 | 0.0% |
| `category` | str | 0 | 0.0% |
| `source` | str | 0 | 0.0% |

### First 3 Rows
**Error reading file:** `Import tabulate` failed.  Use pip or conda to install the tabulate package.

## File: `eligible_markets.parquet`
- **Shape:** 7,801 rows, 7 columns

### Columns & Missing Values
| Column | Dtype | Missing Values | % Missing |
|---|---|---|---|
| `condition_id` | str | 0 | 0.0% |
| `question` | str | 0 | 0.0% |
| `resolution` | bool | 0 | 0.0% |
| `resolution_date` | datetime64[us, UTC] | 0 | 0.0% |
| `closing_prob` | float64 | 0 | 0.0% |
| `volume` | float64 | 0 | 0.0% |
| `source` | str | 0 | 0.0% |

### First 3 Rows
**Error reading file:** `Import tabulate` failed.  Use pip or conda to install the tabulate package.

## File: `prices_sample.parquet`
- **Shape:** 100,000 rows, 4 columns

### Columns & Missing Values
| Column | Dtype | Missing Values | % Missing |
|---|---|---|---|
| `market_id` | int64 | 0 | 0.0% |
| `outcome` | str | 0 | 0.0% |
| `price` | float64 | 0 | 0.0% |
| `timestamp` | str | 0 | 0.0% |

### First 3 Rows
**Error reading file:** `Import tabulate` failed.  Use pip or conda to install the tabulate package.

## File: `acled_clean.parquet`
- **Shape:** 427,786 rows, 9 columns

### Columns & Missing Values
| Column | Dtype | Missing Values | % Missing |
|---|---|---|---|
| `event_id_cnty` | str | 0 | 0.0% |
| `event_date` | datetime64[us] | 0 | 0.0% |
| `year` | int64 | 0 | 0.0% |
| `event_type` | str | 0 | 0.0% |
| `sub_event_type` | str | 0 | 0.0% |
| `country` | str | 0 | 0.0% |
| `fatalities` | int64 | 0 | 0.0% |
| `disorder_type` | str | 0 | 0.0% |
| `civilian_targeting` | str | 334,134 | 78.1% |

### First 3 Rows
**Error reading file:** object of type 'float' has no len()

## File: `signal_monthly.parquet`
- **Shape:** 1,040 rows, 10 columns

### Columns & Missing Values
| Column | Dtype | Missing Values | % Missing |
|---|---|---|---|
| `country` | str | 0 | 0.0% |
| `month` | str | 0 | 0.0% |
| `fatality_sum` | int64 | 0 | 0.0% |
| `battle_count` | int64 | 0 | 0.0% |
| `protest_count` | int64 | 0 | 0.0% |
| `total_events` | int64 | 0 | 0.0% |
| `rolling_3m_fatalities` | int64 | 0 | 0.0% |
| `rolling_3m_battles` | int64 | 0 | 0.0% |
| `raw_cii` | float64 | 0 | 0.0% |
| `proto_cii` | float64 | 0 | 0.0% |

### First 3 Rows
**Error reading file:** `Import tabulate` failed.  Use pip or conda to install the tabulate package.

## File: `aligned_contracts.parquet`
- **Shape:** 871 rows, 17 columns

### Columns & Missing Values
| Column | Dtype | Missing Values | % Missing |
|---|---|---|---|
| `condition_id` | str | 0 | 0.0% |
| `question` | str | 0 | 0.0% |
| `resolution` | bool | 0 | 0.0% |
| `resolution_date` | datetime64[us, UTC] | 0 | 0.0% |
| `closing_prob` | float64 | 0 | 0.0% |
| `volume` | float64 | 0 | 0.0% |
| `source` | str | 0 | 0.0% |
| `country` | str | 0 | 0.0% |
| `signal_month` | str | 0 | 0.0% |
| `fatality_sum` | int64 | 0 | 0.0% |
| `battle_count` | int64 | 0 | 0.0% |
| `protest_count` | int64 | 0 | 0.0% |
| `rolling_3m_fatalities` | int64 | 0 | 0.0% |
| `raw_cii` | float64 | 0 | 0.0% |
| `proto_cii` | float64 | 0 | 0.0% |
| `rolling_3m_battles` | int64 | 0 | 0.0% |
| `market_prob` | float64 | 0 | 0.0% |

### First 3 Rows
**Error reading file:** `Import tabulate` failed.  Use pip or conda to install the tabulate package.

