"""Download the published timetable (static GTFS) and keep every version of it."""

import hashlib
import logging
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

from .config import USER_AGENT, Agency

log = logging.getLogger(__name__)

# file in the zip -> (table, {our column: expression over the file's columns})
FILES = {
    "routes.txt": (
        "raw.gtfs_routes",
        "route_id, route_short_name, route_long_name, route_type::integer",
    ),
    "stops.txt": ("raw.gtfs_stops", "stop_id, stop_name, stop_lat::double, stop_lon::double"),
    "trips.txt": (
        "raw.gtfs_trips",
        "trip_id, route_id, service_id, direction_id::integer, trip_headsign",
    ),
    "stop_times.txt": (
        "raw.gtfs_stop_times",
        "trip_id, stop_sequence::integer, stop_id, arrival_time",
    ),
    "calendar_dates.txt": (
        "raw.gtfs_calendar_dates",
        "service_id, date, exception_type::integer",
    ),
}


def content_version(archive: Path) -> str:
    """Hash the file contents, not the zip, whose timestamps change on every download."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(archive) as z:
        for name in sorted(FILES):
            digest.update(name.encode())
            digest.update(z.read(name))
    return digest.hexdigest()[:12]


def load_archive(con, agency_id: str, archive: Path, fetched_ts: int) -> str | None:
    """Load one GTFS zip. Returns its version, or None if that version is already loaded."""
    version = content_version(archive)
    known = con.execute(
        "select 1 from raw.gtfs_versions where agency = ? and version = ?", [agency_id, version]
    ).fetchone()
    if known:
        return None
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(archive) as z:
        con.begin()
        try:
            for name, (table, columns) in FILES.items():
                path = Path(tmp) / name
                path.write_bytes(z.read(name))
                con.execute(
                    f"insert into {table} select ?, ?, {columns} "
                    "from read_csv(?, all_varchar = true, header = true)",
                    [agency_id, version, str(path)],
                )
            con.execute(
                "insert into raw.gtfs_versions values (?, ?, ?)", [agency_id, version, fetched_ts]
            )
            con.commit()
        except Exception:
            con.rollback()
            raise
    return version


def refresh(con, agency: Agency) -> str | None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "gtfs.zip"
        response = httpx.get(
            agency.static_url,
            headers={"User-Agent": USER_AGENT},
            timeout=60,
            follow_redirects=True,
        )
        response.raise_for_status()
        path.write_bytes(response.content)
        version = load_archive(con, agency.id, path, int(time.time()))
    log.info("%s timetable: %s", agency.id, version or "unchanged")
    return version
