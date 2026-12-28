with timetable as (
    select r.agency, r.route_id, r.short_name, r.long_name
    from {{ source('raw', 'gtfs_routes') }} r
    join {{ source('raw', 'gtfs_versions') }} v using (agency, version)
    qualify row_number() over (partition by r.agency, r.route_id order by v.fetched_ts desc) = 1
)

select * from timetable
union all
-- The archive has route numbers only.
select distinct 'mbta', route_id, route_id, null from {{ source('raw', 'mbta_bus_events') }}
