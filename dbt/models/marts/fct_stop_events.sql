{{ config(materialized='incremental', incremental_strategy='delete+insert',
          unique_key=['agency', 'service_date']) }}
-- One row per bus arrival at a stop, for every agency, with its delay and the weather.
with events as (
    select agency, service_date, trip_id, stop_sequence, stop_id, route_id, direction_id,
        scheduled_s, actual_s
    from {{ ref('int_rt__stop_arrivals') }}
    where status = 'observed'
    union all
    select agency, service_date, trip_id, stop_sequence, stop_id, route_id, direction_id,
        scheduled_s, actual_s
    from {{ ref('stg_mbta__stop_events') }}
),

wanted as (
    select * from events
    {{ new_or_recent_dates() }}
),

timed as (
    select *,
        actual_s - scheduled_s as delay_s,
        {{ service_day_start_ts('service_date', agency_timezone('agency')) }} + scheduled_s
            as scheduled_ts
    from wanted
)

select
    t.agency, t.service_date, t.trip_id, t.stop_sequence, t.stop_id, t.route_id, t.direction_id,
    t.scheduled_s, t.actual_s, t.delay_s,
    to_timestamp(t.scheduled_ts)::timestamp as scheduled_at_utc,
    ((t.scheduled_s // 3600) % 24)::integer as hour_local,
    isodow(t.service_date)::integer as day_of_week,
    h.name is not null as is_holiday,
    w.temperature_c, w.precipitation_mm, w.snowfall_cm, w.wind_kmh, w.weather,
    -- Buses wait at the first stop, so "arrival" there says nothing about delay.
    t.stop_sequence > 1
        and t.delay_s between {{ var('min_delay_s') }} and {{ var('max_delay_s') }}
        as is_usable,
    t.delay_s between {{ var('on_time_early_s') }} and {{ var('on_time_late_s') }} as is_on_time
from timed t
left join {{ ref('holidays') }} h
    on h.agency = t.agency and h.service_date = t.service_date
left join {{ ref('stg_weather__hourly') }} w
    on w.agency = t.agency
    and w.hour_utc = date_trunc('hour', to_timestamp(t.scheduled_ts)::timestamp)
