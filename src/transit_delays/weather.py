"""Hourly weather from Open-Meteo (free for non-commercial use, CC BY 4.0, no key)."""

import logging
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from .config import USER_AGENT, Agency

log = logging.getLogger(__name__)
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
FIELDS = "temperature_2m,precipitation,snowfall,wind_speed_10m"


def fetch(url: str, agency: Agency, start: date, end: date) -> pd.DataFrame:
    response = httpx.get(
        url,
        params={
            "latitude": agency.latitude,
            "longitude": agency.longitude,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "hourly": FIELDS,
            "timezone": "UTC",
        },
        headers={"User-Agent": USER_AGENT},
        timeout=30,
    )
    response.raise_for_status()
    hourly = response.json()["hourly"]
    frame = pd.DataFrame(
        {
            "agency": agency.id,
            "hour_utc": pd.to_datetime(hourly["time"]),
            "temperature_c": hourly["temperature_2m"],
            "precipitation_mm": hourly["precipitation"],
            "snowfall_cm": hourly["snowfall"],
            "wind_kmh": hourly["wind_speed_10m"],
        }
    )
    return frame.dropna()


def refresh(con, agency: Agency, start: date, end: date) -> int:
    """Store hourly weather for start to end. The archive lags, so recent hours are topped up."""
    frame = fetch(ARCHIVE, agency, start, end)
    recent = max(start, end - timedelta(days=6))
    top_up = fetch(FORECAST, agency, recent, end)
    frame = pd.concat([frame, top_up]).drop_duplicates(["agency", "hour_utc"], keep="first")
    con.register("weather_batch", frame)
    con.execute("insert or replace into raw.weather select * from weather_batch")
    con.unregister("weather_batch")
    log.info("%s weather: %d hours", agency.id, len(frame))
    return len(frame)


def forecast_at(agency: Agency, local: datetime) -> dict[str, float]:
    """Forecast for the hour of a local time (up to 16 days ahead)."""
    hour = local.replace(tzinfo=ZoneInfo(agency.timezone)).astimezone(UTC)
    hour = hour.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    frame = fetch(FORECAST, agency, hour.date(), hour.date())
    match = frame[frame["hour_utc"] == hour].drop(columns=["agency", "hour_utc"])
    if match.empty:
        raise ValueError(f"no forecast for {local}")
    return match.iloc[0].to_dict()
