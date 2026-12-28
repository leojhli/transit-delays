"""Load saved GTFS-Realtime snapshots into DuckDB. Safe to run again at any time."""

import gzip
import logging
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from .config import RAW_DIR

log = logging.getLogger(__name__)

# A prediction for a stop 40 minutes away says nothing about when the bus really arrived, and
# keeping them all would be about ten times the rows. The raw files still have everything.
HORIZON_S = 600

TU_COLUMNS = [
    "agency", "feed_ts", "trip_id", "start_date", "start_time", "route_id", "trip_ts",
    "trip_relationship", "stop_id", "stop_sequence", "arrival_ts", "stop_relationship",
]  # fmt: skip
VP_COLUMNS = [
    "agency", "feed_ts", "vehicle_id", "trip_id", "start_date", "route_id", "latitude",
    "longitude", "stop_sequence", "stop_status", "vehicle_ts",
]  # fmt: skip
SNAPSHOT_COLUMNS = [
    "agency", "feed", "file", "fetched_ts", "feed_ts", "entities", "bytes", "is_duplicate",
    "error",
]  # fmt: skip


def parse_trip_updates(agency: str, message) -> list[tuple]:
    now = message.header.timestamp
    rows = []
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        trip = update.trip
        for stop in update.stop_time_update:
            # Some feeds only fill in departure, for example at the first stop.
            arrival = stop.arrival.time or stop.departure.time or None
            if arrival is not None and arrival > now + HORIZON_S:
                continue
            rows.append(
                (
                    agency, now, trip.trip_id, trip.start_date, trip.start_time, trip.route_id,
                    update.timestamp or None, trip.schedule_relationship, stop.stop_id,
                    stop.stop_sequence, arrival, stop.schedule_relationship,
                )
            )  # fmt: skip
    return rows


def parse_vehicle_positions(agency: str, message) -> list[tuple]:
    rows = []
    for entity in message.entity:
        if not entity.HasField("vehicle"):
            continue
        v = entity.vehicle
        rows.append(
            (
                agency, message.header.timestamp, v.vehicle.id or entity.id, v.trip.trip_id,
                v.trip.start_date, v.trip.route_id, v.position.latitude, v.position.longitude,
                v.current_stop_sequence, v.current_status, v.timestamp or None,
            )
        )  # fmt: skip
    return rows


PARSERS = {
    "tu": ("raw.trip_updates", TU_COLUMNS, parse_trip_updates),
    "vp": ("raw.vehicle_positions", VP_COLUMNS, parse_vehicle_positions),
}


def _insert(con, table: str, columns: list[str], rows: list[tuple]) -> None:
    if not rows:
        return
    batch = pa.table(dict(zip(columns, map(list, zip(*rows, strict=True)), strict=True)))
    con.register("batch", batch)
    con.execute(f"insert into {table} ({', '.join(columns)}) select * from batch")
    con.unregister("batch")


def load_snapshots(con, root: Path = RAW_DIR, batch_size: int = 200) -> dict[str, int]:
    """Load every snapshot file not loaded before. Returns counts for the log."""
    done = {r[0] for r in con.execute("select file from raw.snapshots").fetchall()}
    seen = set(
        con.execute(
            "select agency, feed, feed_ts from raw.snapshots where feed_ts is not null"
        ).fetchall()
    )
    files = sorted((path.relative_to(root).as_posix(), path) for path in root.glob("*/*/*/*.pb.gz"))
    files = [(name, path) for name, path in files if name not in done]
    totals = {"files": 0, "rows": 0, "duplicates": 0, "errors": 0}

    for start in range(0, len(files), batch_size):
        snapshots, rows = [], {feed: [] for feed in PARSERS}
        for name, path in files[start : start + batch_size]:
            agency, feed, day, filename = name.split("/")
            if feed not in PARSERS:
                continue
            fetched = datetime.strptime(day + filename[:6], "%Y-%m-%d%H%M%S").replace(tzinfo=UTC)
            record = [agency, feed, name, int(fetched.timestamp())]
            try:
                body = gzip.decompress(path.read_bytes())
                message = gtfs_realtime_pb2.FeedMessage()
                message.ParseFromString(body)
                feed_ts = message.header.timestamp
                if not feed_ts:
                    raise ValueError("no header timestamp")
            except (DecodeError, OSError, EOFError, ValueError) as exc:
                snapshots.append((*record, None, None, None, False, str(exc) or repr(exc)))
                totals["errors"] += 1
                continue
            # The same feed timestamp twice means the agency had not refreshed yet.
            duplicate = (agency, feed, feed_ts) in seen
            seen.add((agency, feed, feed_ts))
            snapshots.append((*record, feed_ts, len(message.entity), len(body), duplicate, None))
            if duplicate:
                totals["duplicates"] += 1
            else:
                rows[feed].extend(PARSERS[feed][2](agency, message))

        # One transaction per batch: a crash leaves no rows without their snapshot record.
        con.begin()
        try:
            for feed, (table, columns, _) in PARSERS.items():
                _insert(con, table, columns, rows[feed])
                totals["rows"] += len(rows[feed])
            _insert(con, "raw.snapshots", SNAPSHOT_COLUMNS, snapshots)
            con.commit()
        except Exception:
            con.rollback()
            raise
        totals["files"] += len(snapshots)
    log.info("loaded snapshots: %s", totals)
    return totals
