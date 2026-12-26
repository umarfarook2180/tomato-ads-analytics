-- Rollout waves come from the dataset README: wave 1 launched 1 Jun 2026, wave 2 launched 27 Jul 2026.
-- tests/test_models.py cross-checks these dates against the first campaign start / click in each city.
select row_number() over (order by city) as city_id,
       city as city_name,
       case when city in ('Bengaluru', 'Hyderabad', 'Pune', 'Chennai') then 'Wave 1 (early)' else 'Wave 2 (late)' end as rollout_wave,
       case when city in ('Bengaluru', 'Hyderabad', 'Pune', 'Chennai') then date '2026-06-01' else date '2026-07-27' end as boost_launch_date
from (select distinct city from stg_restaurants)
