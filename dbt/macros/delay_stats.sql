{% macro delay_stats() -%}
    count(*) as arrivals,
    round(avg(delay_s) / 60, 2) as mean_delay_min,
    round(median(delay_s) / 60, 2) as median_delay_min,
    round(quantile_cont(delay_s, 0.9) / 60, 2) as p90_delay_min,
    round(100 * avg(is_on_time::integer), 1) as on_time_pct
{%- endmacro %}
