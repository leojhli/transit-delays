-- What happened to every stop seen in the live feed.
select agency, service_date, status, count(*) as stops
from {{ ref('int_rt__stop_arrivals') }}
group by all
