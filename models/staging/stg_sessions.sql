select coalesce(a.canonical_city, s.city) as city, s.date as session_date, s.platform, s.app_version, s.sessions
from read_csv('{{RAW}}/sessions.csv', header = true, auto_detect = true, sample_size = -1) s
left join city_alias a on a.raw_name = s.city
