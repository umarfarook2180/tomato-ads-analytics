-- Orders as exported, cleaned:
--  * city aliases (Bangalore/Bombay/Calcutta/New Delhi) mapped to the canonical name
--  * duplicate order_id rows removed (1,195 exact repeats + 5 repeats that only differ by a NULL customer_id).
--    Rule: keep the row that has a customer_id, then the earliest timestamp.
with src as (
    select * from read_csv('{{RAW}}/orders.csv', header = true, auto_detect = true, sample_size = -1)
),
mapped as (
    select s.* exclude (city),
           coalesce(a.canonical_city, s.city) as city
    from src s
    left join city_alias a on a.raw_name = s.city
),
ranked as (
    select *,
           row_number() over (partition by order_id order by (customer_id is null), order_ts) as rn
    from mapped
)
select order_id, restaurant_id, customer_id, city, order_ts, platform, app_version, payment_method,
       items_value_inr, delivery_fee_inr, discount_inr, status
from ranked
where rn = 1
