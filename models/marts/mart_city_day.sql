-- City x day mart: demand funnel (sessions -> order attempts -> delivered), GMV, ads, weather and festivals.
with o as (
    select city_id, order_date as date,
           count(*) as orders_attempted,
           count(*) filter (where status = 'delivered') as delivered_orders,
           count(*) filter (where status = 'cancelled') as cancelled_orders,
           count(*) filter (where status = 'payment_failed') as payment_failed_orders,
           sum(gmv_inr) as gmv_inr,
           sum(case when is_delivered and is_attributed then items_value_inr else 0 end) as attributed_revenue_inr
    from fact_orders group by 1, 2
),
s as (
    select city_id, session_date as date, sum(sessions) as sessions
    from fact_sessions group by 1, 2
),
a as (
    select city_id, click_date as date, count(*) as clicks, sum(cost_inr) as spend_inr
    from fact_clicks group by 1, 2
),
im as (
    select r.city_id, i.impression_date as date,
           sum(i.impressions) as impressions, sum(i.viewable_impressions) as viewable_impressions
    from fact_impressions i
    join dim_campaign cm on cm.campaign_id = i.campaign_id
    join dim_restaurant r on r.restaurant_id = cm.restaurant_id
    group by 1, 2
)
select c.city_name as city,
       c.rollout_wave,
       c.boost_launch_date,
       d.date_key as date,
       d.study_week as week,
       d.month_label as month,
       d.date_key >= c.boost_launch_date as boost_launched,
       coalesce(o.orders_attempted, 0) as orders_attempted,
       coalesce(o.delivered_orders, 0) as delivered_orders,
       coalesce(o.cancelled_orders, 0) as cancelled_orders,
       coalesce(o.payment_failed_orders, 0) as payment_failed_orders,
       coalesce(o.gmv_inr, 0) as gmv_inr,
       coalesce(o.attributed_revenue_inr, 0) as attributed_revenue_inr,
       coalesce(s.sessions, 0) as sessions,
       coalesce(a.clicks, 0) as clicks,
       coalesce(a.spend_inr, 0) as spend_inr,
       coalesce(im.impressions, 0) as impressions,
       coalesce(im.viewable_impressions, 0) as viewable_impressions,
       k.rain_mm,
       k.is_festival,
       k.festival_name
from dim_city c
cross join dim_date d
left join o on o.city_id = c.city_id and o.date = d.date_key
left join s on s.city_id = c.city_id and s.date = d.date_key
left join a on a.city_id = c.city_id and a.date = d.date_key
left join im on im.city_id = c.city_id and im.date = d.date_key
left join fact_city_calendar k on k.city_id = c.city_id and k.calendar_date = d.date_key
