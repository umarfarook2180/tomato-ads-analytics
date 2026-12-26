-- Campaign x day mart. Impressions come from the daily impressions table, clicks/spend from fact_clicks,
-- attributed orders/revenue are credited to the DAY OF THE CLICK so ROAS lines up with spend.
with clk as (
    select campaign_id, click_date as date,
           count(*) as clicks,
           sum(cost_inr) as spend_inr
    from fact_clicks group by 1, 2
),
att as (
    select k.campaign_id, k.click_date as date,
           count(*) filter (where o.is_delivered) as attributed_orders,
           count(*) as attributed_orders_all,
           sum(o.gmv_inr) as attributed_revenue_inr,
           count(distinct o.attributed_click_id) filter (where o.is_delivered) as converted_clicks
    from fact_orders o
    join fact_clicks k on k.click_id = o.attributed_click_id
    group by 1, 2
),
days as (
    select campaign_id, impression_date as date from fact_impressions
    union
    select campaign_id, date from clk
)
select x.campaign_id,
       cm.restaurant_id,
       r.restaurant_name,
       c.city_name as city,
       c.rollout_wave,
       r.cuisine,
       cm.objective,
       cm.cpc_bid_inr,
       cm.daily_budget_inr,
       x.date,
       d.study_week as week,
       d.month_label as month,
       coalesce(i.impressions, 0) as impressions,
       coalesce(i.viewable_impressions, 0) as viewable_impressions,
       coalesce(clk.clicks, 0) as clicks,
       coalesce(clk.spend_inr, 0) as spend_inr,
       coalesce(att.attributed_orders, 0) as attributed_orders,
       coalesce(att.attributed_orders_all, 0) as attributed_orders_all,
       coalesce(att.attributed_revenue_inr, 0) as attributed_revenue_inr,
       coalesce(att.converted_clicks, 0) as converted_clicks
from days x
join dim_campaign cm on cm.campaign_id = x.campaign_id
join dim_restaurant r on r.restaurant_id = cm.restaurant_id
join dim_city c on c.city_id = r.city_id
join dim_date d on d.date_key = x.date
left join fact_impressions i on i.campaign_id = x.campaign_id and i.impression_date = x.date
left join clk on clk.campaign_id = x.campaign_id and clk.date = x.date
left join att on att.campaign_id = x.campaign_id and att.date = x.date
