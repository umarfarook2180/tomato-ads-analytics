select c.city_id, k.calendar_date, k.rain_mm, k.is_festival, k.festival_name
from stg_calendar k
join dim_city c on c.city_name = k.city
