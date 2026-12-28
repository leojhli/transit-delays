select
    agency, hour_utc, temperature_c, precipitation_mm, snowfall_cm, wind_kmh,
    case
        when snowfall_cm > 0 then 'snow'
        when precipitation_mm >= 1 then 'rain'
        when precipitation_mm > 0 then 'light rain'
        else 'dry'
    end as weather
from {{ source('raw', 'weather') }}
