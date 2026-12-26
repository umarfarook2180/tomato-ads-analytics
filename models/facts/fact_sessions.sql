select c.city_id, s.session_date, s.platform, s.app_version, s.sessions
from stg_sessions s
join dim_city c on c.city_name = s.city
