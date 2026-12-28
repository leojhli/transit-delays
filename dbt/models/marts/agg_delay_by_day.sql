select agency, service_date, {{ delay_stats() }}
from {{ ref('fct_stop_events') }}
where is_usable
group by all
