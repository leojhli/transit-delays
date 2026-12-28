"""Paths and the agencies this project knows about."""

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_DIR = Path(os.environ.get("TRANSIT_PROJECT_DIR", Path(__file__).resolve().parents[2]))
DATA_DIR = Path(os.environ.get("TRANSIT_DATA_DIR", PROJECT_DIR / "data"))
RAW_DIR = DATA_DIR / "raw"
DB_PATH = Path(os.environ.get("TRANSIT_DB", DATA_DIR / "transit.duckdb"))
REPORT_DIR = DATA_DIR / "reports"
MODEL_DIR = DATA_DIR / "models"
MEMORY_LIMIT = os.environ.get("TRANSIT_DB_MEMORY", "4GB")
USER_AGENT = "transit-delays/0.1 (student project)"


@dataclass(frozen=True)
class Agency:
    id: str
    name: str
    timezone: str
    latitude: float
    longitude: float
    static_url: str | None = None
    feeds: dict[str, str] = field(default_factory=dict)


_GRT = "https://webapps.regionofwaterloo.ca/api/grt-routes/api"

AGENCIES = {
    # The trailing /1 matters. The same URLs without it still answer 200, but the data in
    # them stopped on 2026-02-16. /1 is buses and /2 is the ION light rail.
    "grt": Agency(
        id="grt",
        name="Grand River Transit",
        timezone="America/Toronto",
        latitude=43.4643,
        longitude=-80.5204,
        static_url=f"{_GRT}/staticfeeds/1",
        # Short names (tu = trip updates, vp = vehicle positions) keep raw file paths under
        # the 260-character Windows limit.
        feeds={
            "tu": f"{_GRT}/tripupdates/1",
            "vp": f"{_GRT}/vehiclepositions/1",
        },
    ),
    # Backfilled from the MBTA's public LAMP archive, not collected by this project.
    "mbta": Agency(
        id="mbta",
        name="MBTA (Boston)",
        timezone="America/New_York",
        latitude=42.3601,
        longitude=-71.0589,
    ),
}

MBTA_ARCHIVE_URL = "https://performancedata.mbta.com/lamp/tableau/bus/LAMP_ALL_Bus_Events.parquet"
