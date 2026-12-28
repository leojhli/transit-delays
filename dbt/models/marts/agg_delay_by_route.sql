select f.agency, f.route_id, r.short_name, r.long_name, {{ delay_stats() }}
from {{ ref('fct_stop_events') }} f
join {{ ref('dim_routes') }} r using (agency, route_id)
where f.is_usable
group by all
