select s.agency, s.stop_id, s.stop_name, s.latitude, s.longitude
from {{ source('raw', 'gtfs_stops') }} s
join {{ source('raw', 'gtfs_versions') }} v using (agency, version)
qualify row_number() over (partition by s.agency, s.stop_id order by v.fetched_ts desc) = 1
union all
select 'mbta', stop_id, max(stop_name), null, null
from {{ source('raw', 'mbta_bus_events') }}
group by stop_id
