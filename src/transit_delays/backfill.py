"""Backfill real MBTA bus arrivals from the agency's public LAMP archive.

The archive is one 10 GB parquet file with a row group per service date, so DuckDB can read
a single day and a few columns over HTTP (about 5 MB).
"""

import logging
from datetime import date, timedelta

from .config import MBTA_ARCHIVE_URL

log = logging.getLogger(__name__)


def backfill(con, start: date, end: date, url: str = MBTA_ARCHIVE_URL) -> int:
    con.execute("install httpfs; load httpfs")
    done = {
        r[0]
        for r in con.execute("select distinct service_date from raw.mbta_bus_events").fetchall()
    }
    total = 0
    day = start
    while day <= end:
        if day not in done:
            # JOIN means both the schedule and the bus's own report exist for this stop.
            rows = con.execute(
                """
                insert into raw.mbta_bus_events
                select service_date, route_id, trip_id, direction_id, stop_id, stop_name,
                       stop_sequence, vehicle_label, plan_stop_departure_sam,
                       stop_arrival_seconds, point_type
                from read_parquet(?)
                where service_date = ? and schedule_joined = 'JOIN'
                  and plan_stop_departure_sam is not null
                """,
                [url, day],
            ).fetchone()[0]
            log.info("mbta %s: %d rows", day, rows)
            total += rows
        day += timedelta(days=1)
    return total
