-- Restaurant x day panel (every restaurant, every day) for restaurant-level difference-in-differences.
-- campaign_live = the restaurant's Boost campaign is scheduled to run that day.
with o as (
    select restaurant_id, order_date as date,
           count(*) as orders_attempted,
           count(*) filter (where is_delivered) as delivered_orders,
           sum(gmv_inr) as gmv_inr,
           sum(case when is_delivered and is_attributed then items_value_inr else 0 end) as attributed_revenue_inr,
           count(*) filter (where is_delivered and is_attributed) as attributed_orders
    from fact_orders group by 1, 2
),
a as (
    select restaurant_id, click_date as date, count(*) as clicks, sum(cost_inr) as spend_inr
    from fact_clicks group by 1, 2
)
select r.restaurant_id,
       r.restaurant_name,
       c.city_name as city,
       c.rollout_wave,
       r.cuisine,
       r.is_advertiser,
       r.first_campaign_start,
       d.date_key as date,
       d.study_week as week,
       coalesce(o.orders_attempted, 0) as orders_attempted,
       coalesce(o.delivered_orders, 0) as delivered_orders,
       coalesce(o.gmv_inr, 0) as gmv_inr,
       coalesce(o.attributed_orders, 0) as attributed_orders,
       coalesce(o.attributed_revenue_inr, 0) as attributed_revenue_inr,
       coalesce(a.clicks, 0) as clicks,
       coalesce(a.spend_inr, 0) as spend_inr,
       coalesce(cm.campaign_id is not null, false) as campaign_live
from dim_restaurant r
join dim_city c on c.city_id = r.city_id
cross join dim_date d
left join dim_campaign cm on cm.restaurant_id = r.restaurant_id and d.date_key between cm.start_date and cm.end_date
left join o on o.restaurant_id = r.restaurant_id and o.date = d.date_key
left join a on a.restaurant_id = r.restaurant_id and a.date = d.date_key
