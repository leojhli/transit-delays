-- Late: the agency answered, but with old data.
{{ config(severity='warn') }}
select agency, feed, file, feed_age_s from {{ ref('stg_rt__snapshots') }} where feed_age_s > 120
