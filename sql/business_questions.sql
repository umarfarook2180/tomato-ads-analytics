-- =====================================================================================================
-- The 15 business questions. One query per question; every query runs on the marts in the DuckDB warehouse
-- (data/processed/tomato.duckdb).  analytics/answers.py parses the "-- @Qn" headers and builds res_answers.
--   value_col = column holding the headline number, label_col = column holding the headline label (optional)
-- Definitions are in docs/metric_definitions.md (GMV = delivered items value; spend = sum of click cost; CTR on
-- served impressions; conversion = attributed delivered orders / clicks; ROAS = attributed revenue / spend;
-- attribution = last click, same customer + restaurant, within 24h; week 1 = Mon 6 Apr 2026).
-- =====================================================================================================

-- @Q1 | value_col=gmv_inr | unit=INR
SELECT SUM(gmv_inr) AS gmv_inr
FROM mart_orders;

-- @Q2 | value_col=restaurants_ran_boost | unit=restaurants
SELECT COUNT(DISTINCT restaurant_id) AS restaurants_ran_boost
FROM dim_campaign;

-- @Q3 | value_col=ctr | unit=ratio
SELECT SUM(clicks) * 1.0 / SUM(impressions) AS ctr,
       SUM(clicks) * 1.0 / SUM(viewable_impressions) AS ctr_on_viewable_impressions
FROM mart_ads_daily;

-- @Q4 | value_col=click_to_order_share | unit=ratio
SELECT SUM(converted_clicks) * 1.0 / SUM(clicks) AS click_to_order_share,
       SUM(attributed_orders) * 1.0 / SUM(clicks) AS conversion_rate_orders_per_click
FROM mart_ads_daily;

-- @Q5 | value_col=ad_spend_inr | unit=INR
SELECT SUM(spend_inr) AS ad_spend_inr
FROM mart_ads_daily;

-- @Q6 | value_col=roas | unit=x
SELECT SUM(attributed_revenue_inr) / SUM(spend_inr) AS roas,
       SUM(attributed_revenue_inr) AS attributed_revenue_inr,
       SUM(spend_inr) AS ad_spend_inr
FROM mart_ads_daily;

-- @Q7 | value_col=ctr | label_col=city | unit=ratio
SELECT city, SUM(clicks) * 1.0 / SUM(impressions) AS ctr
FROM mart_ads_daily
GROUP BY city
ORDER BY ctr DESC;

-- @Q8 | value_col=conversion_rate | label_col=cuisine | unit=ratio
SELECT cuisine, SUM(attributed_orders) * 1.0 / SUM(clicks) AS conversion_rate
FROM mart_ads_daily
GROUP BY cuisine
ORDER BY conversion_rate DESC;

-- @Q9 | value_col=aov_difference_inr | unit=INR
SELECT AVG(items_value_inr) FILTER (WHERE is_advertiser)     AS aov_advertisers_inr,
       AVG(items_value_inr) FILTER (WHERE NOT is_advertiser) AS aov_non_advertisers_inr,
       AVG(items_value_inr) FILTER (WHERE is_advertiser) - AVG(items_value_inr) FILTER (WHERE NOT is_advertiser) AS aov_difference_inr,
       AVG(items_value_inr) FILTER (WHERE is_advertiser) / AVG(items_value_inr) FILTER (WHERE NOT is_advertiser) - 1 AS aov_difference_pct
FROM mart_orders o
JOIN dim_city c ON c.city_name = o.city
WHERE o.is_delivered AND o.order_date >= c.boost_launch_date;

-- @Q10 | value_col=week | unit=week
WITH w AS (
    SELECT week, MIN(date) AS week_start, SUM(gmv_inr) AS gmv_inr
    FROM mart_city_day WHERE city = 'Kolkata' GROUP BY week
), x AS (
    SELECT week, week_start, gmv_inr, LAG(gmv_inr) OVER (ORDER BY week) AS previous_week_gmv_inr FROM w
)
SELECT week, week_start, gmv_inr, previous_week_gmv_inr,
       gmv_inr - previous_week_gmv_inr AS change_inr,
       gmv_inr / previous_week_gmv_inr - 1 AS change_pct
FROM x ORDER BY gmv_inr LIMIT 1;

-- @Q11 | value_col=cancelled_share | unit=ratio
SELECT COUNT(*) FILTER (WHERE status = 'cancelled') * 1.0 / COUNT(*)      AS cancelled_share,
       COUNT(*) FILTER (WHERE status = 'payment_failed') * 1.0 / COUNT(*) AS payment_failed_share,
       COUNT(*) AS order_attempts
FROM mart_orders;

-- @Q12 | value_col=spend_inr | label_col=restaurant_name | unit=INR
SELECT restaurant_id, restaurant_name, SUM(spend_inr) AS spend_inr
FROM mart_ads_daily
GROUP BY restaurant_id, restaurant_name
ORDER BY spend_inr DESC LIMIT 5;

-- @Q13 | value_col=top_decile_spend_share | unit=ratio
WITH s AS (
    SELECT restaurant_id, SUM(spend_inr) AS spend_inr FROM mart_ads_daily GROUP BY restaurant_id
), r AS (
    SELECT spend_inr, ROW_NUMBER() OVER (ORDER BY spend_inr DESC) AS rnk, COUNT(*) OVER () AS n FROM s
)
SELECT SUM(spend_inr) FILTER (WHERE rnk <= FLOOR(n * 0.1)) / SUM(spend_inr) AS top_decile_spend_share,
       FLOOR(MAX(n) * 0.1) AS advertisers_in_top_decile,
       MAX(n) AS advertisers
FROM r;

-- @Q14 | value_col=change_pct | unit=ratio
WITH w AS (
    SELECT week, SUM(gmv_inr) AS gmv_inr FROM mart_city_day WHERE week IN (20, 21) GROUP BY week
)
SELECT MAX(gmv_inr) FILTER (WHERE week = 21) AS week21_gmv_inr,
       MAX(gmv_inr) FILTER (WHERE week = 20) AS week20_gmv_inr,
       MAX(gmv_inr) FILTER (WHERE week = 21) - MAX(gmv_inr) FILTER (WHERE week = 20) AS change_inr,
       MAX(gmv_inr) FILTER (WHERE week = 21) / MAX(gmv_inr) FILTER (WHERE week = 20) - 1 AS change_pct
FROM w;

-- @Q15 | value_col=distinct_customers | unit=customers
SELECT COUNT(DISTINCT customer_id) AS distinct_customers
FROM mart_orders
WHERE is_attributed AND is_delivered;
