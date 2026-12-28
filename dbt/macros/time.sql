{# GTFS counts seconds from "noon minus 12 hours" local time, not from midnight. The two
   differ on the days the clocks change, and trips after midnight run past 24:00:00. #}
{% macro service_day_start_ts(service_date, timezone) -%}
    (epoch(({{ service_date }} + interval 12 hour) at time zone {{ timezone }})::bigint - 43200)
{%- endmacro %}

{% macro gtfs_time_to_s(column) -%}
    (split_part({{ column }}, ':', 1)::integer * 3600
     + split_part({{ column }}, ':', 2)::integer * 60
     + split_part({{ column }}, ':', 3)::integer)
{%- endmacro %}

{% macro agency_timezone(agency) -%}
    case {{ agency }} when 'grt' then 'America/Toronto' when 'mbta' then 'America/New_York' end
{%- endmacro %}

{# Incremental filter: skip only the dates that are finished. "Finished" counts back from the
   newest date built for that agency, not from today. The computer may have been off for days,
   and the last minutes collected before that still have to be added to their own date. #}
{% macro new_or_recent_dates() -%}
    {% if is_incremental() %}
    where (agency, service_date) not in (
        select agency, service_date
        from (
            select agency, service_date, max(service_date) over (partition by agency) as newest
            from (select distinct agency, service_date from {{ this }})
        )
        where service_date < newest - {{ var('rebuild_days') }}
    )
    {% endif %}
{%- endmacro %}
