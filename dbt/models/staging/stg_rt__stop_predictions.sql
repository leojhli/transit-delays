select
    agency, feed_ts, trip_id, stop_id, stop_sequence, route_id, trip_ts, arrival_ts,
    strptime(start_date, '%Y%m%d')::date as service_date,
    stop_relationship = 1 as is_skipped
from {{ source('raw', 'trip_updates') }}
where trip_id <> '' and start_date <> ''
  and trip_relationship <> 3  -- cancelled trips never arrive
