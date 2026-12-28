"""Snapshots in, delays out: runs the real loaders and dbt on a tiny made-up network."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from helpers import trip_updates, vehicles

from transit_delays import dashboard, load, static
from transit_delays.collect import save_snapshot
from transit_delays.db import connect

DBT = Path(__file__).parents[1] / "dbt"
MIDNIGHT = int(datetime(2026, 12, 6, tzinfo=ZoneInfo("America/Toronto")).timestamp())
START = MIDNIGHT + 25 * 3600  # the service day of the 6th, but 1 am on the 7th


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    root = tmp_path_factory.mktemp("p")
    archive = root / "gtfs.zip"
    trips = {"LIVE": 5, "GHOST": 5, "LOST": 2}
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(
            "routes.txt", "route_id,route_short_name,route_long_name,route_type\n7,7,King,3\n"
        )
        z.writestr(
            "stops.txt",
            "stop_id,stop_name,stop_lat,stop_lon\n"
            + "".join(f"S{i},Stop {i},43.4,-80.5\n" for i in range(1, 6)),
        )
        z.writestr(
            "trips.txt",
            "route_id,service_id,trip_id,trip_headsign,direction_id\n"
            + "".join(f"7,D,{t},Mall,0\n" for t in trips),
        )
        z.writestr(
            "stop_times.txt",
            "trip_id,arrival_time,stop_id,stop_sequence\n"
            + "".join(
                f"{t},25:0{i - 1}:00,S{i},{i}\n" for t, n in trips.items() for i in range(1, n + 1)
            ),
        )
        z.writestr("calendar_dates.txt", "service_id,date,exception_type\nD,20261206,1\n")

    def poll(at, updates, running):
        when = datetime.fromtimestamp(at, UTC)
        save_snapshot(root / "raw", "grt", "tu", trip_updates(at, updates), when)
        save_snapshot(root / "raw", "grt", "vp", vehicles(at, running), when)

    ghost = [(i, START + 60 * (i - 1)) for i in range(1, 6)]  # only repeats the timetable
    # LIVE reaches stop 2 at 90 s late (first guess was 20 s), skips 3, and is still going to 5.
    # LOST disappears while its bus is 5 minutes from stop 2.
    poll(
        START + 60,
        {
            "LIVE": [
                (1, START - 200),
                (2, START + 80),
                (3, None),
                (4, START + 240),
                (5, START + 300),
            ],
            "GHOST": ghost,
            "LOST": [(2, START + 360)],
        },
        [("V1", "LIVE", 2), ("V2", "LOST", 1)],
    )
    poll(
        START + 160,
        {"LIVE": [(2, START + 150), (4, START + 250), (5, START + 320)], "GHOST": ghost},
        [("V1", "LIVE", 2)],
    )
    poll(START + 240, {"LIVE": [(4, START + 250), (5, START + 320)]}, [("V1", "LIVE", 4)])
    poll(START + 460, {"LIVE": [(5, START + 470)]}, [("V1", "LIVE", 5)])

    path = root / "t.duckdb"
    with connect(path) as c:
        static.load_archive(c, "grt", archive, START - 86400)
        load.load_snapshots(c, root / "raw")
        c.execute("insert into raw.weather values ('grt', '2026-12-07 06:00', -4, 0.2, 0.3, 10)")
        # The archive records this stop twice. The second record is an hour off.
        c.executemany(
            "insert into raw.mbta_bus_events values (?, '1', 'M', 0, 'A', 'A St', ?, 'V', ?, ?, 'mid')",
            [(date(2026, 12, 20), 2, 30000, 30120), (date(2026, 12, 20), 2, 30000, 33600)],
        )
    dbt_build(path)
    with connect(path, read_only=True) as c:
        yield c


def dbt_build(path):
    env = os.environ | {
        "TRANSIT_DB": str(path),
        "DBT_TARGET_PATH": str(path.parent / "target"),
        "DBT_LOG_PATH": str(path.parent / "logs"),
    }
    run = subprocess.run(
        [str(Path(sys.executable).with_name("dbt")), "build", "--project-dir", DBT, "--profiles-dir", DBT],
        env=env, capture_output=True, text=True, encoding="utf-8", check=False,
    )  # fmt: skip
    assert run.returncode == 0, run.stdout[-3000:]


def test_every_stop_gets_the_right_status(con):
    got = con.execute(
        "select trip_id, stop_sequence, status from intermediate.int_rt__stop_arrivals"
    ).fetchall()
    assert {(t, s): status for t, s, status in got} == {
        ("LIVE", 1): "observed",
        ("LIVE", 2): "observed",
        ("LIVE", 3): "skipped",
        ("LIVE", 4): "observed",
        ("LIVE", 5): "still in progress",
        ("LOST", 2): "not confirmed",
        **{("GHOST", i): "no vehicle" for i in range(1, 6)},
    }


def test_delay_uses_the_last_prediction_and_the_service_day(con):
    got = con.execute(
        """select stop_sequence, delay_s, is_usable, hour_local, scheduled_at_utc, weather
        from marts.fct_stop_events where agency = 'grt' order by 1"""
    ).fetchall()
    # 1 am in Waterloo on the 7th is 6 am UTC, and still belongs to the 6th.
    assert got == [
        (1, -200, False, 1, datetime(2026, 12, 7, 6, 0), "snow"),
        (2, 90, True, 1, datetime(2026, 12, 7, 6, 1), "snow"),
        (4, 70, True, 1, datetime(2026, 12, 7, 6, 3), "snow"),
    ]


def test_repeated_archive_rows_collapse_to_the_closest(con):
    assert con.execute(
        "select delay_s from marts.fct_stop_events where agency = 'mbta'"
    ).fetchall() == [(120,)]


def test_dashboard_and_exports(con, tmp_path):
    page = dashboard.build(con, tmp_path / "d.html").read_text(encoding="utf-8")
    payload = page.split("const DATA = ", 1)[1].split(";\n", 1)[0]
    data = json.loads(payload)["agencies"]
    assert data["grt"]["totals"]["arrivals"] == 2
    assert data["grt"]["model"] is None or data["grt"]["model"]["agency"] == "grt"
    folder = dashboard.export_bi(con, tmp_path / "bi")
    assert {p.stem for p in folder.iterdir()} == set(dashboard.BI_TABLES)


def test_data_saved_just_before_a_long_shutdown_is_not_lost(con, tmp_path):
    """The last minutes before the PC goes off are only processed when it comes back on, which can
    be days later."""
    path = tmp_path / "t.duckdb"
    source = con.execute("select path from duckdb_databases() where path is not null").fetchone()[0]
    shutil.copy(source, path)
    at = START + 500
    body = trip_updates(at, {"LIVE": [(5, START + 480)]})
    save_snapshot(tmp_path / "raw", "grt", "tu", body, datetime.fromtimestamp(at, UTC))
    # Back on: a new day's feed arrives, so the old trip is no longer "in progress".
    later = at + 5 * 86400
    body = trip_updates(later, {})
    save_snapshot(tmp_path / "raw", "grt", "tu", body, datetime.fromtimestamp(later, UTC))
    with connect(path) as c:
        load.load_snapshots(c, tmp_path / "raw")
    dbt_build(path)
    with connect(path, read_only=True) as c:
        got = c.execute(
            "select delay_s from marts.fct_stop_events where agency = 'grt' and stop_sequence = 5"
        ).fetchall()
    assert got == [(240,)]
