-- Order-grain mart used by dashboards and the AI analyst. Denormalised star-schema join.
select o.order_id,
       o.order_ts,
       o.order_date,
       d.study_week as week,
       d.week_start,
       d.month_label as month,
       c.city_name as city,
       c.rollout_wave,
       r.restaurant_id,
       r.restaurant_name,
       r.cuisine,
       o.platform,
       o.app_version,
       o.payment_method,
       o.status,
       o.customer_id,
       o.items_value_inr,
       o.delivery_fee_inr,
       o.discount_inr,
       o.is_delivered,
       o.gmv_inr,
       o.is_attributed,
       o.attributed_click_id,
       case when o.is_delivered and o.is_attributed then o.items_value_inr else 0 end as attributed_revenue_inr,
       r.is_advertiser,
       (cm.campaign_id is not null) as boost_live_at_order
from fact_orders o
join dim_restaurant r on r.restaurant_id = o.restaurant_id
join dim_city c on c.city_id = o.city_id
join dim_date d on d.date_key = o.order_date
left join dim_campaign cm
       on cm.restaurant_id = o.restaurant_id and o.order_date between cm.start_date and cm.end_date
