-- A low match rate means a new timetable came out and was not downloaded.
select agency, service_date,
    avg((status = 'not in timetable')::integer) as unmatched
from {{ ref('int_rt__stop_arrivals') }}
group by all
having count(*) >= 500 and unmatched > 0.05
