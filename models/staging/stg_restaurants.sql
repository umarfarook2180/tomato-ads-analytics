select r.restaurant_id, r.name as restaurant_name,
       coalesce(a.canonical_city, r.city) as city,
       r.cuisine, r.rating, r.avg_item_price, r.onboarded_at
from read_csv('{{RAW}}/restaurants.csv', header = true, auto_detect = true, sample_size = -1) r
left join city_alias a on a.raw_name = r.city
