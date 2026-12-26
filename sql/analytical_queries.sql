-- Analytical queries behind the dashboards and the incrementality / root-cause narrative.
-- Run in DuckDB:  duckdb data/processed/tomato.duckdb < sql/analytical_queries.sql   (or via python, see README)

-- A1. Funnel: impressions -> clicks -> attributed orders -> revenue, by city
SELECT city, SUM(impressions) AS impressions, SUM(clicks) AS clicks, SUM(clicks) * 1.0 / SUM(impressions) AS ctr,
       SUM(attributed_orders) AS attributed_orders, SUM(attributed_orders) * 1.0 / SUM(clicks) AS conversion_rate,
       SUM(spend_inr) AS spend_inr, SUM(attributed_revenue_inr) / SUM(spend_inr) AS naive_roas
FROM mart_ads_daily GROUP BY city ORDER BY spend_inr DESC;

-- A2. Naive ROAS depends on the attribution window (see res_attribution_sensitivity, built in analytics/answers.py)
SELECT window_hours, attributed_delivered_orders, roas FROM res_attribution_sensitivity ORDER BY window_hours;

-- A3. Parallel-trends input: weekly orders per restaurant-day, wave-1 vs wave-2 ADVERTISERS (clean window ends 26 Jul)
SELECT week, rollout_wave, AVG(delivered_orders) AS orders_per_restaurant_day
FROM mart_restaurant_day
WHERE is_advertiser AND date < DATE '2026-07-27'
GROUP BY week, rollout_wave ORDER BY week, rollout_wave;

-- A4. Raw 2x2 difference-in-differences (no fixed effects) on advertisers: the intuition behind the regression
WITH p AS (
    SELECT rollout_wave,
           CASE WHEN date >= DATE '2026-06-22' THEN 'post' ELSE 'pre' END AS period,   -- 22 Jun: every wave-1 campaign is live
           delivered_orders
    FROM mart_restaurant_day WHERE is_advertiser AND date < DATE '2026-07-27' AND (date < DATE '2026-06-01' OR date >= DATE '2026-06-22')
), m AS (
    SELECT rollout_wave, period, AVG(delivered_orders) AS orders FROM p GROUP BY ALL
)
SELECT (MAX(orders) FILTER (WHERE rollout_wave LIKE 'Wave 1%' AND period = 'post') - MAX(orders) FILTER (WHERE rollout_wave LIKE 'Wave 1%' AND period = 'pre'))
     - (MAX(orders) FILTER (WHERE rollout_wave LIKE 'Wave 2%' AND period = 'post') - MAX(orders) FILTER (WHERE rollout_wave LIKE 'Wave 2%' AND period = 'pre'))
       AS raw_did_orders_per_restaurant_day
FROM m;

-- A5. Week-21 funnel for Kolkata vs the 4 weeks before
SELECT week, SUM(sessions) AS sessions, SUM(orders_attempted) AS attempts, SUM(delivered_orders) AS delivered,
       SUM(delivered_orders) * 1.0 / SUM(orders_attempted) AS delivered_per_attempt, SUM(gmv_inr) AS gmv_inr
FROM mart_city_day WHERE city = 'Kolkata' AND week BETWEEN 17 AND 23 GROUP BY week ORDER BY week;

-- A6. The planted cause: payment failure rate by platform x version x method, Kolkata, week 21
SELECT platform, app_version, payment_method, COUNT(*) AS attempts,
       COUNT(*) FILTER (WHERE status = 'payment_failed') AS failed,
       COUNT(*) FILTER (WHERE status = 'payment_failed') * 1.0 / COUNT(*) AS failure_rate
FROM mart_orders WHERE city = 'Kolkata' AND week = 21 GROUP BY ALL ORDER BY failure_rate DESC LIMIT 5;

-- A7. Budget utilisation and overshoot by campaign
SELECT campaign_id, SUM(spend_inr) AS spend_inr, SUM(daily_budget_inr) FILTER (WHERE impressions > 0) AS budget_on_delivery_days,
       SUM(spend_inr) / SUM(daily_budget_inr) FILTER (WHERE impressions > 0) AS utilisation,
       COUNT(*) FILTER (WHERE spend_inr > daily_budget_inr) AS days_over_budget
FROM mart_ads_daily GROUP BY campaign_id ORDER BY days_over_budget DESC LIMIT 20;

-- A8. Advertiser spend concentration (Lorenz-style deciles)
WITH s AS (SELECT restaurant_id, SUM(spend_inr) AS spend_inr FROM mart_ads_daily GROUP BY restaurant_id),
     r AS (SELECT spend_inr, NTILE(10) OVER (ORDER BY spend_inr DESC) AS decile FROM s)
SELECT decile, SUM(spend_inr) / (SELECT SUM(spend_inr) FROM s) AS share_of_spend FROM r GROUP BY decile ORDER BY decile;
