from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
MODELS_DIR = ROOT / "models"
DB_PATH = PROCESSED_DIR / "tomato.duckdb"

# Attribution window for "attributed orders" (see docs/metric_definitions.md for why 24h).
ATTRIBUTION_HOURS = 24

# Model build order (dbt would infer this from ref(); we list it explicitly to keep the project dependency-free).
BUILD_ORDER = {
    "staging": ["stg_orders", "stg_clicks", "stg_impressions", "stg_campaigns", "stg_restaurants", "stg_sessions", "stg_calendar"],
    "dimensions": ["dim_city", "dim_date", "dim_restaurant", "dim_campaign"],
    "facts": ["fact_clicks", "fact_orders", "fact_impressions", "fact_sessions", "fact_city_calendar"],
    "marts": ["mart_orders", "mart_ads_daily", "mart_city_day", "mart_restaurant_day"],
}

# Tables shipped as parquet in data/processed so the app deploys without the 130 MB raw CSVs.
EXPORT_TABLES = [
    "dim_city", "dim_date", "dim_restaurant", "dim_campaign",
    "mart_orders", "mart_ads_daily", "mart_city_day", "mart_restaurant_day",
    "fact_sessions",
]
