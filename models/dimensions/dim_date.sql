-- Week convention: study_week 1 starts Monday 6 Apr 2026 (the first day of data), weeks run Mon-Sun.
-- The data spans exactly 26 such weeks; study_week = iso_week - 14.
select d::date as date_key,
       year(d) as year,
       month(d) as month,
       strftime(d, '%b %Y') as month_label,
       date_trunc('month', d)::date as month_start,
       weekofyear(d) as iso_week,
       (date_diff('day', date '2026-04-06', d::date) // 7) + 1 as study_week,
       date_trunc('week', d)::date as week_start,
       isodow(d) as day_of_week,
       isodow(d) >= 6 as is_weekend
from generate_series(date '2026-04-06', date '2026-10-04', interval 1 day) t(d)
