select agency, case when day_of_week <= 5 then 'weekday' else 'weekend' end as day_type,
    hour_local, {{ delay_stats() }}
from {{ ref('fct_stop_events') }}
where is_usable
group by all
