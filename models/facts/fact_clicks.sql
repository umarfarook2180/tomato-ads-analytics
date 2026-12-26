-- One row per Boost click. Spend = sum(cost_inr) (what the restaurant was actually charged).
select k.click_id,
       k.campaign_id,
       k.restaurant_id,
       r.city_id,
       k.customer_id,
       k.click_ts,
       k.click_ts::date as click_date,
       k.cost_inr,
       k.platform,
       k.click_ts::date < c.start_date as is_before_campaign_start
from stg_clicks k
join dim_campaign c on c.campaign_id = k.campaign_id
join dim_restaurant r on r.restaurant_id = k.restaurant_id
