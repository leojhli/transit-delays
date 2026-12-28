import argparse
import logging
from datetime import UTC, date, datetime, timedelta

from .config import AGENCIES

log = logging.getLogger(__name__)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="transit")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("collect", help="poll the live feed until stopped")
    p.add_argument("--agency", default="grt", choices=[k for k, a in AGENCIES.items() if a.feeds])
    p.add_argument("--every", type=int, default=30, help="seconds between polls")
    p.add_argument("--hours", type=float, help="stop after this many hours")
    sub.add_parser("load", help="load new snapshots into DuckDB")
    sub.add_parser("static", help="download the timetable if it changed")
    p = sub.add_parser("weather", help="refresh hourly weather for every day we have data for")
    p.add_argument("--days", type=int, help="only the last N days")
    p = sub.add_parser("backfill", help="load past MBTA bus arrivals from the public archive")
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    sub.add_parser("train", help="train and score the models for each agency with enough data")
    sub.add_parser("dashboard", help="write the dashboard page and the Power BI / Tableau files")
    p = sub.add_parser("predict", help="how late a timetabled bus will probably be")
    p.add_argument("--agency", default="mbta", choices=AGENCIES)
    p.add_argument("--route", required=True)
    p.add_argument("--stop", required=True, help="stop id")
    p.add_argument("--at", required=True, type=datetime.fromisoformat, help="2026-12-29T08:15")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "collect":
        from .collect import run

        run(AGENCIES[args.agency], args.every, args.hours * 3600 if args.hours else None)
        return

    from . import backfill, load, static, weather
    from .db import connect

    # Several readers can share the file, but only one writer at a time can open it.
    with connect(read_only=args.command in {"train", "predict", "dashboard"}) as con:
        if args.command == "load":
            load.load_snapshots(con)
        elif args.command == "static":
            for agency in AGENCIES.values():
                if agency.static_url:
                    static.refresh(con, agency)
        elif args.command == "backfill":
            backfill.backfill(con, args.start, args.end)
        elif args.command == "train":
            train_all(con)
        elif args.command == "dashboard":
            from . import dashboard

            dashboard.build(con)
            dashboard.export_bi(con)
        elif args.command == "predict":
            predict(con, args)
        elif args.command == "weather":
            today = datetime.now(UTC).date()
            for agency_id, first in first_days(con).items():
                start = max(first, today - timedelta(days=args.days)) if args.days else first
                weather.refresh(con, AGENCIES[agency_id], start, today)


def train_all(con) -> None:
    from . import train

    for agency_id in AGENCIES:
        try:
            report = train.train_agency(con, agency_id)
        except train.NotEnoughData as exc:
            log.warning("%s: %s", agency_id, exc)
            continue
        for kind, result in report["comparisons"].items():
            for name, scores in result["scores"].items():
                print(f"{agency_id:5} {kind:8} {name:26} {scores['mae_min']:.2f} min average error")


def predict(con, args) -> None:
    from . import train, weather

    agency = AGENCIES[args.agency]
    result = train.predict_planned(
        con, agency.id, args.route, args.stop, args.at, weather.forecast_at(agency, args.at)
    )
    print(
        f"Route {args.route} at stop {args.stop}, due {result['scheduled']}: "
        f"about {result['delay_min']:+.1f} min against the timetable"
    )


def first_days(con) -> dict[str, date]:
    """The first day of data for each agency that has any."""
    return dict(
        con.execute("""
            select agency, min(to_timestamp(feed_ts))::date from raw.snapshots
            where feed_ts is not null group by 1
            union all
            select 'mbta', min(service_date) from raw.mbta_bus_events having count(*) > 0
        """).fetchall()
    )


if __name__ == "__main__":
    main()
