"""The DuckDB file and its raw tables. dbt builds everything after this layer."""

from pathlib import Path

import duckdb

from .config import DB_PATH, MEMORY_LIMIT

SCHEMA = """
create schema if not exists raw;

-- One row per file the collector saved, including the ones that could not be read.
create table if not exists raw.snapshots (
    agency varchar, feed varchar, file varchar primary key,
    fetched_ts bigint, feed_ts bigint, entities integer, bytes integer,
    is_duplicate boolean, error varchar
);
create table if not exists raw.trip_updates (
    agency varchar, feed_ts bigint, trip_id varchar, start_date varchar, start_time varchar,
    route_id varchar, trip_ts bigint, trip_relationship integer, stop_id varchar,
    stop_sequence integer, arrival_ts bigint, stop_relationship integer
);
create table if not exists raw.vehicle_positions (
    agency varchar, feed_ts bigint, vehicle_id varchar, trip_id varchar, start_date varchar,
    route_id varchar, latitude double, longitude double, stop_sequence integer,
    stop_status integer, vehicle_ts bigint
);

create table if not exists raw.gtfs_versions (
    agency varchar, version varchar, fetched_ts bigint, primary key (agency, version)
);
create table if not exists raw.gtfs_routes (
    agency varchar, version varchar, route_id varchar, short_name varchar, long_name varchar,
    route_type integer
);
create table if not exists raw.gtfs_stops (
    agency varchar, version varchar, stop_id varchar, stop_name varchar,
    latitude double, longitude double
);
create table if not exists raw.gtfs_trips (
    agency varchar, version varchar, trip_id varchar, route_id varchar, service_id varchar,
    direction_id integer, headsign varchar
);
create table if not exists raw.gtfs_stop_times (
    agency varchar, version varchar, trip_id varchar, stop_sequence integer, stop_id varchar,
    arrival_time varchar
);
create table if not exists raw.gtfs_calendar_dates (
    agency varchar, version varchar, service_id varchar, service_date varchar,
    exception_type integer
);

create table if not exists raw.weather (
    agency varchar, hour_utc timestamp, temperature_c double, precipitation_mm double,
    snowfall_cm double, wind_kmh double, primary key (agency, hour_utc)
);
create table if not exists raw.mbta_bus_events (
    service_date date, route_id varchar, trip_id varchar, direction_id integer,
    stop_id varchar, stop_name varchar, stop_sequence integer, vehicle_id varchar,
    scheduled_s bigint, actual_s bigint, point_type varchar
);
"""


def connect(path: Path = DB_PATH, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # DuckDB takes 80% of memory by default, which can bring a laptop to a halt.
    con = duckdb.connect(str(path), read_only, config={"memory_limit": MEMORY_LIMIT})
    con.execute("set timezone = 'UTC'")
    if not read_only:
        con.execute(SCHEMA)
    return con
