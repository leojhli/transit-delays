"""Build the dashboard page and the files for Power BI or Tableau from the dbt tables."""

import json
import logging
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from .config import AGENCIES, DATA_DIR, REPORT_DIR

log = logging.getLogger(__name__)

BI_TABLES = {
    "routes": "select * from marts.dim_routes",
    "stops": "select * from marts.dim_stops",
    "delay_by_weather": "select * from marts.agg_delay_by_weather",
    "collection_quality": "select * from marts.quality_collection",
    # Sums and counts, not averages, so a BI tool can group them any way and stay correct.
    "delays": """
        select agency, service_date, route_id, direction_id, hour_local, is_holiday,
            coalesce(weather, 'unknown') as weather, count(*) as arrivals,
            sum(delay_s)::bigint as total_delay_s, sum(is_on_time::integer) as on_time_arrivals
        from marts.fct_stop_events where is_usable group by all
    """,
}


def rows(con, sql: str, params=()) -> list[dict]:
    cursor = con.execute(sql, params)
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, r, strict=True)) for r in cursor.fetchall()]


def agency_data(con, agency: str) -> dict | None:
    totals = rows(
        con,
        # From the daily summary: scanning every arrival again would need far more memory.
        """select sum(arrivals)::bigint as arrivals, count(*) as days,
            min(service_date) as first_day, max(service_date) as last_day,
            sum(mean_delay_min * arrivals) / sum(arrivals) as mean_delay_min,
            sum(on_time_pct * arrivals) / sum(arrivals) as on_time_pct
        from marts.agg_delay_by_day where agency = ?""",
        [agency],
    )[0]
    if not totals["arrivals"]:
        return None
    model_path = REPORT_DIR / f"model_{agency}.json"
    # A route needs some history before its average means anything.
    enough = max(5, totals["arrivals"] // 5000)
    return {
        "name": AGENCIES[agency].name,
        "collected": bool(AGENCIES[agency].feeds),
        "totals": totals,
        "hours": rows(
            con,
            """select day_type, hour_local, mean_delay_min, arrivals
            from marts.agg_delay_by_hour where agency = ? and arrivals >= ? order by hour_local""",
            [agency, enough],
        ),
        "routes": rows(
            con,
            """select short_name as route, long_name, mean_delay_min, on_time_pct, arrivals
            from marts.agg_delay_by_route where agency = ? and arrivals >= ?
            order by mean_delay_min desc""",
            [agency, enough],
        ),
        "days": rows(
            con,
            """select d.service_date, d.mean_delay_min, d.on_time_pct, d.arrivals, h.name as holiday
            from marts.agg_delay_by_day d left join staging.holidays h using (agency, service_date)
            where d.agency = ? order by d.service_date""",
            [agency],
        ),
        "weather": rows(
            con,
            """select weather, days, arrivals, mean_delay_min, extra_delay_vs_dry_min
            from marts.agg_delay_by_weather where agency = ?
            order by array_position(['dry', 'light rain', 'rain', 'snow'], weather)""",
            [agency],
        ),
        "quality": rows(
            con,
            """select fetched_date_utc as day, feed, snapshots, hours_covered, gaps, longest_gap_s,
                late_snapshots, duplicate_snapshots, unreadable_snapshots
            from marts.quality_collection where agency = ? order by day desc, feed limit 60""",
            [agency],
        ),
        "model": json.loads(model_path.read_text()) if model_path.exists() else None,
    }


def build(con, out: Path | None = None) -> Path:
    out = out or REPORT_DIR / "dashboard.html"
    data = {
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "agencies": {a: d for a in AGENCIES if (d := agency_data(con, a))},
    }
    # "<" is escaped so no text in the data can close the script tag.
    payload = json.dumps(data, default=str).replace("<", "\\u003c")
    template = files("transit_delays").joinpath("dashboard.html").read_text(encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template.replace("/*DATA*/null", payload), encoding="utf-8")
    log.info("dashboard: %s", out)
    return out


def export_bi(con, folder: Path | None = None) -> Path:
    folder = folder or DATA_DIR / "bi"
    folder.mkdir(parents=True, exist_ok=True)
    for name, sql in BI_TABLES.items():
        target = (folder / f"{name}.csv").as_posix().replace("'", "''")
        con.execute(f"copy ({sql}) to '{target}' (header, delimiter ',')")
    log.info("Power BI / Tableau files: %s", folder)
    return folder
