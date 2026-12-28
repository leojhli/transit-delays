-- No feature may come from later than 10 minutes before the bus was due.
select f.agency, f.trip_id, f.stop_sequence
from {{ ref('ml_features') }} f
join {{ ref('fct_stop_events') }} e
    on e.agency = f.agency and e.service_date = f.service_date and e.trip_id = f.trip_id
    and e.stop_sequence = f.stop_sequence - f.stops_away
where e.actual_s > f.scheduled_s - {{ var('lead_s') }} or e.delay_s <> f.bus_delay_s
