{{ config(materialized='incremental', incremental_strategy='delete+insert',
          unique_key=['agency', 'service_date']) }}
-- The feed never says "arrived". It keeps updating the predicted time and drops the stop
-- about a minute after the bus passes, so the last prediction is the best arrival estimate.
select
    agency, service_date, trip_id, stop_sequence,
    max(feed_ts) as last_seen_ts,
    count(*) as times_seen,
    arg_max(stop_id, feed_ts) as stop_id,
    arg_max(arrival_ts, feed_ts) filter (where not is_skipped) as arrival_ts,
    arg_max(is_skipped, feed_ts) as is_skipped
from {{ ref('stg_rt__stop_predictions') }}
{{ new_or_recent_dates() }}
group by all
