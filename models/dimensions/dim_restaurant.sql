select r.restaurant_id,
       r.restaurant_name,
       c.city_id,
       r.cuisine,
       r.rating,
       r.avg_item_price,
       r.onboarded_at,
       cm.restaurant_id is not null as is_advertiser,
       cm.start_date as first_campaign_start
from stg_restaurants r
join dim_city c on c.city_name = r.city
left join stg_campaigns cm on cm.restaurant_id = r.restaurant_id
