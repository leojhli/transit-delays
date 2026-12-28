-- Match each arrival with the timetable that was in force, and say whether to trust it.
with predictions as (
    select *, {{ service_day_start_ts('service_date', agency_timezone('agency')) }} as day_ts
    from {{ ref('int_rt__last_predictions') }}
),

feed_end as (
    select agency, max(feed_ts) as last_feed_ts
    from {{ source('raw', 'snapshots') }}
    where feed = 'tu'
    group by 1
),

scheduled as (
    select p.*, s.route_id, s.direction_id, s.scheduled_s
    from predictions p
    left join {{ ref('stg_gtfs__stop_times') }} s
        on s.agency = p.agency and s.trip_id = p.trip_id
        and s.stop_sequence = p.stop_sequence and s.stop_id = p.stop_id
    -- Prefer the newest timetable from before the service day ended, else the oldest one.
    qualify row_number() over (
        partition by p.agency, p.service_date, p.trip_id, p.stop_sequence
        order by (s.version_ts <= p.day_ts + 86400) desc nulls last,
            case when s.version_ts <= p.day_ts + 86400 then -s.version_ts else s.version_ts end
    ) = 1
)

select
    s.agency, s.service_date, s.trip_id, s.stop_sequence, s.stop_id, s.route_id,
    s.direction_id, s.scheduled_s, s.arrival_ts - s.day_ts as actual_s, s.last_seen_ts,
    case
        when s.is_skipped then 'skipped'
        when s.arrival_ts is null then 'no time given'
        when s.scheduled_s is null then 'not in timetable'
        -- With no vehicle behind it, the "prediction" is only the timetable repeated.
        when v.trip_id is null then 'no vehicle'
        when s.last_seen_ts >= f.last_feed_ts then 'still in progress'
        -- It vanished while the bus was still on its way, so there was no arrival to see.
        when s.arrival_ts > s.last_seen_ts + 30 then 'not confirmed'
        else 'observed'
    end as status
from scheduled s
join feed_end f using (agency)
left join {{ ref('stg_rt__tracked_trips') }} v using (agency, service_date, trip_id)
