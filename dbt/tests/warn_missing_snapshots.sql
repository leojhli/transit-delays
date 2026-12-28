-- Missing: more than 90 s between two snapshots means arrivals in between were not seen.
{{ config(severity='warn') }}
select agency, feed, file, gap_s from {{ ref('stg_rt__snapshots') }} where gap_s > 90
