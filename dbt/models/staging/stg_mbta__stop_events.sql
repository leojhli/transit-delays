-- The archive has a few stops twice, for example when two buses covered one trip. Keep the
-- arrival closest to the schedule.
select
    'mbta' as agency, service_date, trip_id, stop_sequence, stop_id, stop_name, route_id,
    direction_id, scheduled_s, actual_s
from {{ source('raw', 'mbta_bus_events') }}
where actual_s is not null
qualify row_number() over (
    partition by service_date, trip_id, stop_sequence
    order by abs(actual_s - scheduled_s), vehicle_id
) = 1
