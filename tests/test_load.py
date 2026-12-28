import zipfile
from datetime import UTC, datetime

import pytest
from helpers import trip_updates, vehicles

from transit_delays import load, static
from transit_delays.collect import save_snapshot
from transit_delays.db import connect

T0 = 1_798_417_800


@pytest.fixture
def con(tmp_path):
    with connect(tmp_path / "t.duckdb") as c:
        yield c


def save(root, feed, body, ts):
    return save_snapshot(root, "grt", feed, body, datetime.fromtimestamp(ts, UTC))


def test_loads_each_file_once(con, tmp_path):
    save(tmp_path, "tu", trip_updates(T0, {"T1": [(1, T0 + 10), (2, T0 + 90)]}), T0)
    save(tmp_path, "vp", vehicles(T0, [("V1", "T1", 1)]), T0)
    assert load.load_snapshots(con, tmp_path)["rows"] == 3
    assert load.load_snapshots(con, tmp_path)["files"] == 0
    assert con.execute("select count(*) from raw.trip_updates").fetchone() == (2,)


def test_repeated_feed_timestamp_is_recorded_but_not_loaded_twice(con, tmp_path):
    body = trip_updates(T0, {"T1": [(1, T0 + 10)]})
    save(tmp_path, "tu", body, T0)
    load.load_snapshots(con, tmp_path)
    save(tmp_path, "tu", body, T0 + 30)  # arrives in a later load, so "seen" must come from the db
    assert load.load_snapshots(con, tmp_path)["duplicates"] == 1
    assert con.execute("select count(*) from raw.trip_updates").fetchone() == (1,)
    assert con.execute("select count(*) from raw.snapshots").fetchone() == (2,)


def test_far_predictions_are_dropped_and_skipped_stops_kept(con, tmp_path):
    stops = [(1, T0 + 10), (2, None), (3, T0 + load.HORIZON_S + 1)]
    save(tmp_path, "tu", trip_updates(T0, {"T1": stops}), T0)
    load.load_snapshots(con, tmp_path)
    rows = con.execute(
        "select stop_sequence, arrival_ts, stop_relationship from raw.trip_updates order by 1"
    ).fetchall()
    assert rows == [(1, T0 + 10, 0), (2, None, 1)]


def test_unreadable_file_is_recorded_and_the_rest_still_loads(con, tmp_path):
    save(tmp_path, "tu", b"<html>oops</html>", T0)
    truncated = save(tmp_path, "tu", trip_updates(T0 + 30, {"T1": [(1, T0)]}), T0 + 30)
    truncated.write_bytes(truncated.read_bytes()[:20])
    save(tmp_path, "tu", trip_updates(T0 + 60, {"T1": [(1, T0 + 70)]}), T0 + 60)
    totals = load.load_snapshots(con, tmp_path)
    assert (totals["errors"], totals["rows"]) == (2, 1)
    assert con.execute("select count(*) from raw.snapshots where error is not null").fetchone() == (
        2,
    )


def make_zip(path, arrival="25:10:00", comment=b""):
    files = {
        "routes.txt": "route_id,route_short_name,route_long_name,route_type\n7,7,King,3\n",
        "stops.txt": 'stop_id,stop_name,stop_lat,stop_lon\nS1,"King, at Queen",43.4,-80.5\n',
        "trips.txt": "route_id,service_id,trip_id,trip_headsign,direction_id\n7,WK,T1,Mall,0\n",
        "stop_times.txt": f"trip_id,arrival_time,stop_id,stop_sequence\nT1,{arrival},S1,1\n",
        "calendar_dates.txt": "service_id,date,exception_type\nWK,20261227,1\n",
    }
    with zipfile.ZipFile(path, "w") as z:
        z.comment = comment
        for name, text in files.items():
            z.writestr(name, text)
    return path


def test_timetable_versions(con, tmp_path):
    first = static.load_archive(con, "grt", make_zip(tmp_path / "a.zip"), 1)
    again = static.load_archive(con, "grt", make_zip(tmp_path / "b.zip", comment=b"x"), 2)
    changed = static.load_archive(con, "grt", make_zip(tmp_path / "c.zip", "25:12:00"), 3)
    assert first and again is None and changed not in (None, first)
    assert con.execute("select count(*) from raw.gtfs_stop_times").fetchone() == (2,)
