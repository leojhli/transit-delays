-- Trips that a real vehicle reported running.
select distinct
    agency, trip_id, strptime(start_date, '%Y%m%d')::date as service_date
from {{ source('raw', 'vehicle_positions') }}
where trip_id <> '' and start_date <> ''
