-- Missing, late and duplicate records in the live feed, per day.
with polls as (
    select agency, feed, fetched_date_utc,
        count(*) as snapshots,
        count(*) filter (where is_duplicate) as duplicate_snapshots,
        count(*) filter (where error is not null) as unreadable_snapshots,
        count(*) filter (where feed_age_s > 120) as late_snapshots,
        count(*) filter (where gap_s > 90) as gaps,
        coalesce(max(gap_s), 0) as longest_gap_s,
        -- Time covered, with any gap over 90 s counted as lost.
        sum(case when gap_s <= 90 then gap_s else 0 end) as covered_s
    from {{ ref('stg_rt__snapshots') }}
    group by all
)

select *, round(covered_s / 3600.0, 2) as hours_covered,
    round(100.0 * covered_s / 86400, 1) as pct_of_day_covered
from polls
