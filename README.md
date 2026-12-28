# Transit delays

Collects live bus positions and arrival predictions, works out how late every bus was at every
stop, and predicts how late the next one will be.

```
live feed (every 30 s) ──> raw files ──┐
published timetable ───────────────────┼──> DuckDB ──> dbt models + tests ──> analysis, dashboard
hourly weather ────────────────────────┤                    │
MBTA archive (past arrivals) ──────────┘                    └──> features ──> prediction models
```

**Stack:** Python, SQL, DuckDB, dbt, Airflow, pandas, scikit-learn, Docker, GitHub Actions

## Two data sources, kept separate

| | Grand River Transit (Waterloo) | MBTA (Boston) |
|---|---|---|
| How it got here | **Collected by this project**, live | **Downloaded** from the agency's public archive |
| Used for | Showing the live pipeline works | Training and testing the models |
| Amount | 12,740 arrivals, from 3.7 hours on 27 December 2026 | 15.7 million arrivals, 8 Nov to 26 Dec 2026 |

A model needs weeks of data, and Grand River Transit has no public archive. The MBTA does, so its
data goes through the same dbt models. All scores below are for Boston. There is no Waterloo model:
collection was a short run, and training needs at least 14 days.

## Results (MBTA, 13 to 26 December 2026)

Average error on about 1 million arrivals from 14 days the models never saw:

| Question | Method | Average error |
|---|---|---|
| Ahead of time (timetable, history, weather) | Route average | 4.02 min |
| | Route and hour median | 3.73 min |
| | **Model** | **3.51 min** |
| 10 minutes before, bus already on the road | Route average | 4.34 min |
| | Assume it stays as late as it is now | 2.30 min |
| | **Model** | **1.90 min** |

- The ahead-of-time model has 12.7% less error than the route average (95% range 8.7 to 17.4%), but
  only 5.9% less than the median for that route and hour. Most of the gain comes from live data.
- The live model has 17.6% less error than assuming nothing changes (16.4 to 19.1%).
- Rain (1 mm an hour or more) added about 0.8 minutes, over 12 days. Snow fell on only 2 days, too
  few to say anything.

## Run it

Needs [uv](https://docs.astral.sh/uv/). On Windows, keep the folder path short (such as
`C:\code\transit-delays`): some packages go over the 260-character path limit otherwise.

```
uv sync
uv run transit collect                                         # optional, Ctrl+C to stop
uv run transit backfill --start 2026-11-08 --end 2026-12-26    # MBTA, about a minute
uv run transit static
uv run transit load
uv run transit weather
uv run dbt build --project-dir dbt --profiles-dir dbt
uv run transit train
uv run transit dashboard                                       # data/reports/dashboard.html
uv run transit predict --route 1 --stop 110 --at 2026-12-29T17:15
uv run pytest
```

### Collect all the time (optional)

The trained models do not need this. It is for building up enough Waterloo data for its own model.

**With Docker (Airflow):** `docker compose up --build -d`, then open http://localhost:8080. The
password is in `docker compose logs airflow`. The collector runs as its own service. Airflow runs
two DAGs: `transit_hourly` (load, weather, dbt, dashboard, and a check that fails when the feed has been silent for a day)
and `transit_daily` (timetable, retraining).

**On Windows without Docker:** `.\scripts\install_tasks.ps1` adds the same jobs to Task Scheduler,
and `-Uninstall` removes them. The outcome of the last run is in `data\last_run.txt`.

Shutting the computer down is safe: everything saved so far is kept, and collecting and processing
pick up again at the next login. Buses that ran while it was off are missed, though, and the
dashboard shows the gap. For the full day, run the collector on a machine that is always on.

### Power BI or Tableau

`transit dashboard` also writes `data/bi/*.csv`. Load `delays.csv` and link it to `routes.csv` on
`agency` and `route_id`. It holds sums and counts, so averages stay right however you slice it:
average delay in minutes = `SUM(total_delay_s) / SUM(arrivals) / 60`.

## How it works

**Arrival times.** The Waterloo feed never says "arrived", and has no delay field. It updates each
stop's predicted time every 30 seconds and drops the stop about a minute after the bus passes. The
last prediction is taken as the arrival time and compared with the timetable. Against 1,466 position
reports from the same buses, it was off by 13 seconds at the median (20 at the 90th percentile).

**What gets left out.** Stops with no vehicle behind them, whose "prediction" is mostly the
timetable repeated. Stops that vanish before the bus gets there. First stops, where buses wait. Delays outside
-20 to +60 minutes. `quality_arrivals` counts every live stop by outcome.

**Data checks.** dbt runs 22 tests on each build. Missing (gaps over 90 seconds), late (data over 2
minutes old) and duplicate snapshots raise warnings. Broken keys, or a timetable that no longer
matches the live feed, stop the build.

**No peeking at the future.** Days are split in order: 14 for past averages, 14 for training, 7 to
decide when to stop, 14 for the final score. A dbt test checks that live features were known 10
minutes before the bus was due.

**Weather and holidays.** Holidays run early whatever the weather, and several were rainy.
Including them made rain look like it *reduced* delays, so the weather comparison leaves them out.

## Limits

- The test period includes Christmas week, which is not a typical two weeks.
- The ahead-of-time scores use the weather that happened. A real forecast would be a bit worse.
- The live score covers buses that had already reported from a stop after the first. That is about
  half of all arrivals.
- The feed URL needs its `/1`. Without it the server still answers, with data from February 2026.

## Data

- [Grand River Transit open data](https://www.grt.ca/about-grt/open-data/), under the Region of
  Waterloo Open Data Licence v2.0, which allows copying, adapting and commercial use. Contains
  information provided by the Regional Municipality of Waterloo under licence
- [MBTA LAMP](https://performancedata.mbta.com/), under the MassDOT Developers License Agreement
- Weather by [Open-Meteo.com](https://open-meteo.com/), CC BY 4.0
