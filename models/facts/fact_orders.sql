-- One row per order attempt (deduplicated). Attribution rule (documented in docs/metric_definitions.md):
--   last-click, same customer + same restaurant, click at or before the order and within {{ATTRIBUTION_HOURS}} hours.
-- GMV counts only delivered orders: items_value_inr (before discount, excluding delivery fee).
with cand as (
    select o.order_id, c.click_id, c.click_ts,
           row_number() over (partition by o.order_id order by c.click_ts desc, c.click_id) as rn
    from stg_orders o
    join fact_clicks c
      on c.customer_id = o.customer_id
     and c.restaurant_id = o.restaurant_id
     and c.click_ts <= o.order_ts
     and o.order_ts <= c.click_ts + interval '{{ATTRIBUTION_HOURS}} hours'
),
attr as (select order_id, click_id, click_ts from cand where rn = 1)
select o.order_id,
       o.restaurant_id,
       r.city_id,
       o.customer_id,
       o.order_ts,
       o.order_ts::date as order_date,
       o.platform,
       o.app_version,
       o.payment_method,
       o.status,
       o.items_value_inr,
       o.delivery_fee_inr,
       o.discount_inr,
       o.status = 'delivered' as is_delivered,
       case when o.status = 'delivered' then o.items_value_inr else 0 end as gmv_inr,
       a.click_id as attributed_click_id,
       a.click_id is not null as is_attributed,
       date_diff('minute', a.click_ts, o.order_ts) as attribution_lag_min
from stg_orders o
join dim_restaurant r on r.restaurant_id = o.restaurant_id
left join attr a on a.order_id = o.order_id
