select
    st.agency, st.version, v.fetched_ts as version_ts, st.trip_id, st.stop_sequence, st.stop_id,
    t.route_id, t.direction_id, {{ gtfs_time_to_s('st.arrival_time') }} as scheduled_s
from {{ source('raw', 'gtfs_stop_times') }} st
join {{ source('raw', 'gtfs_trips') }} t using (agency, version, trip_id)
join {{ source('raw', 'gtfs_versions') }} v using (agency, version)
where st.arrival_time is not null
