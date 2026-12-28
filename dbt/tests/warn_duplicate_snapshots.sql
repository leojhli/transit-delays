-- Duplicate: a few repeats are normal, but over 10% in a day means polling faster than the
-- feed refreshes.
{{ config(severity='warn') }}
select * from {{ ref('quality_collection') }} where duplicate_snapshots > 0.1 * snapshots
