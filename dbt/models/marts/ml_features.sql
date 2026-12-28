{{ config(materialized='incremental', incremental_strategy='delete+insert',
          unique_key=['agency', 'service_date']) }}
-- One row per arrival, with only what was known 10 minutes before it was due.
-- Joining on one hashed key and few columns is about 8 times faster than on the full rows.
with events as (
    select *,
        hash(agency, service_date, trip_id) as trip_key,
        hash(agency, service_date, route_id, direction_id, stop_id) as stop_key,
        scheduled_s - {{ var('lead_s') }} as known_by_s
    from {{ ref('fct_stop_events') }}
    {{ new_or_recent_dates() }}
),

targets as (
    select trip_key, stop_key, stop_sequence, known_by_s from events where is_usable
),

-- Two stops can share a second. Keep the later stop, so the result never depends on row order.
bus_reports as (
    select trip_key, actual_s, max(stop_sequence) as stop_sequence,
        arg_max(delay_s, stop_sequence) as delay_s
    from events group by all
),

stop_visits as (
    select stop_key, actual_s, arg_max(delay_s, (scheduled_s, trip_id)) as delay_s
    from events group by all
),

with_this_bus as (
    select t.*, b.delay_s as bus_delay_s, b.stop_sequence as bus_stop, b.actual_s as bus_s
    from targets t
    asof left join bus_reports b on b.trip_key = t.trip_key and b.actual_s <= t.known_by_s
),

with_previous_bus as (
    select t.*, p.delay_s as previous_bus_delay_s, p.actual_s as previous_s
    from with_this_bus t
    asof left join stop_visits p on p.stop_key = t.stop_key and p.actual_s <= t.known_by_s
)

select e.agency, e.service_date, e.trip_id, e.stop_sequence, e.stop_id, e.route_id,
    e.direction_id, e.scheduled_s, e.hour_local, e.day_of_week, e.is_holiday, e.temperature_c,
    e.precipitation_mm, e.snowfall_cm, e.wind_kmh,
    -- Where this bus was running 10 minutes before. A report from the first stop only says when
    -- the bus pulled in to wait, so it is not used.
    case when f.bus_stop > 1 then f.bus_delay_s end as bus_delay_s,
    case when f.bus_stop > 1 then f.stop_sequence - f.bus_stop end as stops_away,
    case when f.bus_stop > 1 then f.known_by_s - f.bus_s end as bus_report_age_s,
    -- How late the last bus on this route was at this same stop.
    f.previous_bus_delay_s,
    f.known_by_s - f.previous_s as previous_bus_age_s,
    e.delay_s
from events e
join with_previous_bus f using (trip_key, stop_sequence)
where e.is_usable
