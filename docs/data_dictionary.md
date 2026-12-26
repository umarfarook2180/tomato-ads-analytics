# Data dictionary

Warehouse: `data/processed/tomato.duckdb` (built by `python -m pipeline.build`). Layers: **staging** (cleaned raw), **dimensions**, **facts**, **marts** (denormalised for dashboards and the analyst). Keys and tests are declared in `models/schema.yml` and enforced on every build (64 tests).

## Star schema

```
                        dim_date (date_key PK)
                             │
dim_city (city_id PK) ── dim_restaurant (restaurant_id PK, city_id FK) ── dim_campaign (campaign_id PK, restaurant_id FK, UNIQUE)
      │                          │                                              │
      ├── fact_orders ───────────┘ (restaurant_id, city_id, order_date → dim_date)    ├── fact_clicks (campaign_id, restaurant_id, city_id)
      ├── fact_sessions (city_id, session_date)                                        └── fact_impressions (campaign_id, impression_date)
      └── fact_city_calendar (city_id, calendar_date)
```

## Raw files (as received)

| File | Grain | Rows | Notes |
|---|---|---|---|
| `orders.csv` | order attempt | 813,135 | 1,200 duplicate `order_id` rows; 4 city aliases; 400 NULL `customer_id` |
| `ad_clicks.csv` | Boost click | 804,876 | `cost_inr` = charge to the restaurant |
| `ad_impressions.csv` | campaign × day | 30,821 | `impressions`, `viewable_impressions` |
| `campaigns.csv` | campaign | 411 | one campaign per restaurant |
| `restaurants.csv` | restaurant | 1,080 | 120 per city |
| `sessions.csv` | city × day × platform × app version | 4,920 | app traffic |
| `calendar.csv` | city × day | 1,638 | rain (mm), festivals |

## Dimensions

**dim_city** (9) - `city_id` PK, `city_name` (canonical), `rollout_wave` ("Wave 1 (early)" / "Wave 2 (late)"), `boost_launch_date` (1 Jun / 27 Jul 2026).
**dim_date** (182) - `date_key` PK, `year`, `month`, `month_label`, `month_start`, `iso_week`, `study_week` (1-26; week 1 = Mon 6 Apr), `week_start`, `day_of_week`, `is_weekend`.
**dim_restaurant** (1,080) - `restaurant_id` PK, `restaurant_name`, `city_id` FK, `cuisine` (8), `rating` (3.0-4.9), `avg_item_price`, `onboarded_at`, `is_advertiser`, `first_campaign_start`.
**dim_campaign** (411) - `campaign_id` PK, `restaurant_id` FK (unique), `start_date`, `end_date`, `cpc_bid_inr`, `daily_budget_inr` (300/500/800/1200), `objective` (orders / visibility), `scheduled_days`.

## Facts

**fact_orders** (811,935) - `order_id` PK, `restaurant_id`, `city_id`, `customer_id`, `order_ts`, `order_date`, `platform`, `app_version`, `payment_method`, `status` (delivered / cancelled / payment_failed), `items_value_inr`, `delivery_fee_inr`, `discount_inr`, `is_delivered`, `gmv_inr` (= items value if delivered else 0), `attributed_click_id`, `is_attributed`, `attribution_lag_min`.
**fact_clicks** (804,876) - `click_id` PK, `campaign_id`, `restaurant_id`, `city_id`, `customer_id`, `click_ts`, `click_date`, `cost_inr`, `platform`, `is_before_campaign_start`.
**fact_impressions** (30,821) - (`campaign_id`, `impression_date`) PK, `impressions`, `viewable_impressions`.
**fact_sessions** (4,920) - (`city_id`, `session_date`, `platform`, `app_version`) PK, `sessions`.
**fact_city_calendar** (1,638) - (`city_id`, `calendar_date`) PK, `rain_mm`, `is_festival`, `festival_name`.

## Marts (what dashboards and the AI analyst query)

| Mart | Grain | Key columns |
|---|---|---|
| `mart_orders` | order | order_id, order_date, week, month, city, rollout_wave, restaurant_id/name, cuisine, platform, app_version, payment_method, status, items_value_inr, gmv_inr, is_delivered, is_attributed, attributed_revenue_inr, is_advertiser, boost_live_at_order, customer_id |
| `mart_ads_daily` | campaign × day (30,821+) | campaign_id, restaurant, city, cuisine, objective, cpc_bid_inr, daily_budget_inr, date, week, impressions, viewable_impressions, clicks, spend_inr, attributed_orders, attributed_orders_all, attributed_revenue_inr, converted_clicks |
| `mart_city_day` | city × day (1,638) | orders_attempted, delivered/cancelled/payment_failed orders, gmv_inr, sessions, clicks, spend_inr, impressions, rain_mm, is_festival, boost_launched |
| `mart_restaurant_day` | restaurant × day (196,560) | delivered_orders, gmv_inr, attributed orders/revenue, clicks, spend_inr, campaign_live, is_advertiser |

## Result tables (`res_*`, produced by `python -m analytics.run_all`)

`res_answers` (15 questions), `res_incrementality_summary`, `res_did_estimates`, `res_did_permutation`, `res_did_leave_one_out`, `res_event_study`, `res_trends_restaurant_weekly`, `res_trends_city_weekly`, `res_iroas_segments`, `res_attribution_sensitivity`, `res_week21_impact` / `_decomposition` / `_by_city` / `_segments` / `_daily` / `_national` / `_city_week` / `_app_versions` / `_rain_test`, `res_budget_optimizer`, `res_forecast_daily` / `_summary` / `_backtest`, `res_anomaly_alerts`.

## Data-quality findings ("check it before you trust it")

| Finding | Count | Treatment |
|---|---|---|
| Duplicate `order_id` | 1,200 rows (1,195 exact + 5 differing only by NULL `customer_id`) | dropped, keep row with `customer_id` |
| City aliases (Bangalore, Bombay, Calcutta, New Delhi) | 369 order rows | canonical names via `models/seeds/city_alias.csv` |
| NULL `customer_id` | 397 orders after dedupe | kept for GMV; cannot be attributed |
| Clicks before campaign `start_date` | 368 | kept (charged), flagged `is_before_campaign_start` |
| Impression rows before `start_date` | 271 | kept |
| Campaign-days with spend above daily budget | 1,408 (max 1.8x) | kept; reported as budget overshoot |
| Android 7.4.0 / 7.4.1 | 1,747 orders, Kolkata 24-30 Aug only | the planted release behind the week-21 dip |
| Orders referencing missing restaurants / clicks referencing missing campaigns | 0 | referential integrity holds |
