-- Rainy hours may simply fall in rush hour. The adjusted figure compares each arrival with the
-- dry-weather average for the same route, hour and day type, so that mix cancels out. Holidays
-- are left out: they run early whatever the weather, and there are too few to average away.
with usable as (
    select *, day_of_week <= 5 as is_weekday from {{ ref('fct_stop_events') }}
    where is_usable and not is_holiday and weather is not null
),

cells as (
    select agency, route_id, hour_local, is_weekday, weather, avg(delay_s) as delay_s, count(*) as n
    from usable group by all
),

adjusted as (
    select c.agency, c.weather, sum((c.delay_s - d.delay_s) * c.n) / sum(c.n) as extra_s
    from cells c
    join cells d on d.weather = 'dry' and d.agency = c.agency and d.route_id = c.route_id
        and d.hour_local = c.hour_local and d.is_weekday = c.is_weekday
    group by all
),

summary as (
    select agency, weather, count(distinct service_date) as days, {{ delay_stats() }}
    from usable group by all
)

select s.*, round(a.extra_s / 60, 2) as extra_delay_vs_dry_min
from summary s left join adjusted a using (agency, weather)
