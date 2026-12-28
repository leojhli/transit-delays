select
    agency, feed, file, fetched_ts, feed_ts, entities, bytes, is_duplicate, error,
    to_timestamp(fetched_ts)::date as fetched_date_utc,
    fetched_ts - feed_ts as feed_age_s,
    fetched_ts - lag(fetched_ts) over (partition by agency, feed order by fetched_ts)
        as gap_s
from {{ source('raw', 'snapshots') }}
