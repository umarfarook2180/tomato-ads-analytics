select c.date as calendar_date, coalesce(a.canonical_city, c.city) as city, c.rain_mm, c.is_festival, c.festival_name
from read_csv('{{RAW}}/calendar.csv', header = true, auto_detect = true, sample_size = -1) c
left join city_alias a on a.raw_name = c.city
