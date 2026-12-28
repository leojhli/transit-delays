"""Predict how late a bus will be, and check the model honestly.

Two questions, two models:
  planned  "How late does this bus usually run?" Uses the timetable, history and weather.
  live     "How late will it be in 10 minutes?" Also uses where buses are running right now.

Dates are split in order (past -> recent), so a model is only ever scored on days after every
day it learned from.
"""

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from threadpoolctl import threadpool_limits

from .config import MODEL_DIR, REPORT_DIR

log = logging.getLogger(__name__)
MIN_DAYS = 14
SEED = 7
THREADS = int(os.environ.get("TRANSIT_THREADS", "2"))  # for each of the two models

PLANNED = [
    "stop_sequence", "direction_id", "scheduled_s", "day_of_week", "is_holiday",
    "temperature_c", "precipitation_mm", "snowfall_cm", "wind_kmh",
    "hist_route", "hist_route_hour", "hist_route_stop", "hist_route_stop_period",
]  # fmt: skip
LIVE = PLANNED + [
    "bus_delay_s", "stops_away", "bus_report_age_s", "previous_bus_delay_s", "previous_bus_age_s",
]  # fmt: skip
FEATURES = {"planned": PLANNED, "live": LIVE}

# Average past delay at finer and finer detail. Thin groups lean on the coarser level above.
HISTORY = {
    "hist_route": ["route_id"],
    "hist_route_hour": ["route_id", "direction_id", "hour_local"],
    "hist_route_stop": ["route_id", "direction_id", "stop_id"],
    "hist_route_stop_period": ["route_id", "direction_id", "stop_id", "period"],
}
PARENT = {
    "hist_route": None,
    "hist_route_hour": "hist_route",
    "hist_route_stop": "hist_route",
    "hist_route_stop_period": "hist_route_stop",
}
SMOOTHING = 20


class NotEnoughData(RuntimeError):
    pass


@dataclass(frozen=True)
class Split:
    history: list[date]  # past averages come from here
    train: list[date]  # the model learns from here
    valid: list[date]  # decides when to stop training
    test: list[date]  # only used for the final score


def split_dates(dates: list[date]) -> Split:
    dates = sorted(dates)
    n = len(dates)
    if n < MIN_DAYS:
        raise NotEnoughData(f"{n} days of data so far, {MIN_DAYS} needed")
    test, valid = max(3, round(n * 2 / 7)), max(2, round(n / 7))
    learn = dates[: n - test - valid]
    half = len(learn) // 2
    # The averages must not come from the rows the model trains on. If they did, the model would
    # see part of its own answers and trust them too much.
    return Split(learn[:half], learn[half:], dates[n - test - valid : n - test], dates[n - test :])


def add_period(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.assign(period=(frame["hour_local"] // 4).astype("int8"))


def fit_history(cells: pd.DataFrame) -> dict:
    """cells: delay_sum and n for each route, direction, stop and hour."""
    cells = add_period(cells)
    tables = {"overall": float(cells["delay_sum"].sum() / cells["n"].sum())}
    for name, keys in HISTORY.items():
        grouped = cells.groupby(keys, observed=True)[["delay_sum", "n"]].sum().reset_index()
        parent = PARENT[name]
        prior = tables["overall"] if parent is None else lookup(grouped, tables, parent)
        grouped[name] = (grouped["delay_sum"] + SMOOTHING * prior) / (grouped["n"] + SMOOTHING)
        tables[name] = grouped[[*keys, name]]
    return tables


def lookup(frame: pd.DataFrame, tables: dict, name: str) -> np.ndarray:
    """Past average for each row. Falls back a level when a group was never seen."""
    values = frame[HISTORY[name]].merge(tables[name], on=HISTORY[name], how="left")[name]
    values = values.to_numpy(dtype=float, copy=True)
    missing = np.isnan(values)
    if missing.any():
        parent = PARENT[name]
        values[missing] = (
            tables["overall"] if parent is None else lookup(frame[missing], tables, parent)
        )
    return values


def build_matrix(frame: pd.DataFrame, tables: dict, features: list[str]) -> np.ndarray:
    frame = add_period(frame)
    columns = [
        lookup(frame, tables, f)
        if f in HISTORY
        else frame[f].to_numpy(dtype=float, na_value=np.nan)
        for f in features
    ]
    return np.column_stack(columns).astype("float32")


class Baselines:
    """Simple rules any model has to beat. They get every day before the test period."""

    def __init__(self, con, source: str, params: list):
        self.overall = con.execute(f"select median(delay_s) from {source}", params).fetchone()[0]
        self.route_mean = (
            con.execute(
                f"select route_id, avg(delay_s) as delay_s from {source} group by 1", params
            )
            .df()
            .set_index("route_id")["delay_s"]
        )
        self.route_hour = (
            con.execute(
                f"""select route_id, hour_local, median(delay_s) as delay_s
                from {source} group by 1, 2""",
                params,
            )
            .df()
            .set_index(["route_id", "hour_local"])["delay_s"]
        )

    def predict(self, frame: pd.DataFrame) -> dict[str, np.ndarray]:
        mean = frame["route_id"].map(self.route_mean).fillna(self.overall).to_numpy(dtype=float)
        key = pd.MultiIndex.from_frame(frame[["route_id", "hour_local"]])
        median = self.route_hour.reindex(key).to_numpy(dtype=float, copy=True)
        median = np.where(np.isnan(median), self.overall, median)
        now = frame["bus_delay_s"].to_numpy(dtype=float, na_value=np.nan)
        return {
            "always on time": np.zeros(len(frame)),
            "route average": mean,
            "route and hour median": median,
            "bus stays as late as now": np.where(np.isnan(now), median, now),
        }


def score(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float]:
    error = np.abs(actual - predicted)
    return {
        "mae_min": round(float(error.mean()) / 60, 3),
        "rmse_min": round(float(np.sqrt((error**2).mean())) / 60, 3),
        "within_2_min_pct": round(100 * float((error <= 120).mean()), 1),
    }


def improvement_range(dates, actual, model, baseline, rounds: int = 2000) -> list[float]:
    """95% range for "percent lower error". Resamples whole days, since buses on one day share
    the same traffic and are not independent."""
    daily = (
        pd.DataFrame(
            {"d": dates, "m": np.abs(actual - model), "b": np.abs(actual - baseline), "n": 1}
        )
        .groupby("d")
        .sum()
    )
    picks = np.random.default_rng(SEED).integers(0, len(daily), (rounds, len(daily)))
    m, b = daily["m"].to_numpy()[picks].sum(1), daily["b"].to_numpy()[picks].sum(1)
    return [round(float(x), 1) for x in np.percentile(100 * (1 - m / b), [2.5, 97.5])]


DATES = "marts.ml_features where agency = ? and service_date between ? and ?"
COLUMNS = ", ".join(
    ["service_date", "route_id", "stop_id", "hour_local", "delay_s"]
    + [f for f in LIVE if f not in HISTORY]
)


def read_history(con, agency: str, dates: list[date]) -> pd.DataFrame:
    return con.execute(
        f"""select route_id, direction_id, stop_id, hour_local,
            sum(delay_s)::double as delay_sum, count(*) as n
        from {DATES} group by all""",
        [agency, dates[0], dates[-1]],
    ).df()


def read_sample(con, agency: str, dates: list[date], max_rows: int) -> pd.DataFrame:
    """Read some days of features, sampling whole trips when there are more than max_rows."""
    params = [agency, dates[0], dates[-1]]
    total = con.execute(f"select count(*) from {DATES}", params).fetchone()[0]
    keep = round(10_000 * min(1.0, max_rows / max(total, 1)))
    return con.execute(
        f"select {COLUMNS} from {DATES} and hash(trip_id, service_date) % 10000 < {keep}", params
    ).df()


def fit_kind(kind: str, history: dict, train, valid, test, actual) -> dict:
    """Train one model and predict the test period with it."""
    # A thread-local limit. On a busy computer a few threads beat many, because every step of
    # training waits for the slowest thread.
    with threadpool_limits(THREADS):
        features = FEATURES[kind]
        model = HistGradientBoostingRegressor(
            loss="absolute_error",
            learning_rate=0.1,
            max_iter=300,
            max_leaf_nodes=63,
            min_samples_leaf=200,
            early_stopping=True,
            n_iter_no_change=15,
            random_state=SEED,
        )
        model.fit(
            build_matrix(train, history, features),
            train["delay_s"],
            X_val=build_matrix(valid, history, features),
            y_val=valid["delay_s"],
        )
        matrix = build_matrix(test, history, features)
        sample = np.random.default_rng(SEED).choice(len(matrix), min(20_000, len(matrix)), False)
        result = permutation_importance(
            model,
            matrix[sample],
            actual[sample],
            scoring="neg_mean_absolute_error",
            n_repeats=3,
            random_state=SEED,
        )
        ranked = sorted(zip(features, result.importances_mean, strict=True), key=lambda x: -x[1])
        predicted = model.predict(matrix)
    log.info("%s: %d trees, %s", kind, model.n_iter_, score(actual, predicted))
    return {
        "predicted": predicted,
        "importance": {f: round(float(v) / 60, 3) for f, v in ranked},
        "bundle": {"model": model, "history": history, "features": features},
    }


def train_agency(con, agency: str, max_rows: int = 1_000_000) -> dict:
    dates = [
        r[0]
        for r in con.execute(
            "select distinct service_date from marts.ml_features where agency = ?", [agency]
        ).fetchall()
    ]
    split = split_dates(dates)
    history = fit_history(read_history(con, agency, split.history))
    before_test = split.history + split.train + split.valid
    baselines = Baselines(con, DATES, [agency, before_test[0], before_test[-1]])
    train = read_sample(con, agency, split.train, max_rows)
    valid = read_sample(con, agency, split.valid, max_rows // 5)
    test = read_sample(con, agency, split.test, max_rows)
    actual = test["delay_s"].to_numpy(dtype=float)
    log.info("%s: %d training rows, %d test rows", agency, len(train), len(test))

    predictions = baselines.predict(test)
    with ThreadPoolExecutor(len(FEATURES)) as pool:
        jobs = {
            kind: pool.submit(fit_kind, kind, history, train, valid, test, actual)
            for kind in FEATURES
        }
        fitted = {kind: job.result() for kind, job in jobs.items()}
    for kind, result in fitted.items():
        predictions[f"{kind} model"] = result["predicted"]

    reporting = test["bus_delay_s"].notna().to_numpy()
    comparisons = {}
    for kind, names in {
        "planned": ["route average", "route and hour median"],
        "live": ["route average", "bus stays as late as now"],
    }.items():
        # Live rules only make sense for a bus that is already on the road and reporting.
        rows = reporting if kind == "live" else np.ones(len(test), bool)
        model = predictions[f"{kind} model"]
        comparisons[kind] = {
            "rows": int(rows.sum()),
            "scores": {
                name: score(actual[rows], predictions[name][rows])
                for name in [*names, f"{kind} model"]
            },
            "error_reduction_pct": {
                name: {
                    "value": round(
                        100
                        * (
                            1
                            - np.abs(actual - model)[rows].mean()
                            / np.abs(actual - predictions[name])[rows].mean()
                        ),
                        1,
                    ),
                    "range_95": improvement_range(
                        test["service_date"][rows],
                        actual[rows],
                        model[rows],
                        predictions[name][rows],
                    ),
                }
                for name in names
            },
        }

    daily = pd.DataFrame({"service_date": test["service_date"].dt.date.astype(str)})
    for name, values in predictions.items():
        daily[name] = np.abs(actual - values) / 60
    by_day = daily.groupby("service_date").mean().round(3).reset_index().to_dict("records")

    report = {
        "agency": agency,
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "lead_minutes": 10,
        "split": {
            name: {"from": str(days[0]), "to": str(days[-1]), "days": len(days)}
            for name, days in vars(split).items()
        },
        "rows": {"train": len(train), "valid": len(valid), "test": len(test)},
        "all_scores": {name: score(actual, p) for name, p in predictions.items()},
        "comparisons": comparisons,
        "error_by_day": by_day,
        "importance_min": {kind: r["importance"] for kind, r in fitted.items()},
    }
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    for kind, result in fitted.items():
        joblib.dump(result["bundle"], MODEL_DIR / f"{agency}_{kind}.joblib", compress=3)
    path = REPORT_DIR / f"model_{agency}.json"
    path.write_text(json.dumps(report, indent=2))
    return report


def predict_planned(
    con, agency: str, route: str, stop: str, at: datetime, weather: dict, path: Path | None = None
) -> dict:
    """How late the timetabled bus nearest to a local date and time will probably be."""
    path = path or MODEL_DIR / f"{agency}_planned.joblib"
    if not path.exists():
        raise NotEnoughData(f"no model for {agency} yet")
    seconds = at.hour * 3600 + at.minute * 60
    row = con.execute(
        """select route_id, stop_id, direction_id, stop_sequence, scheduled_s, hour_local
        from marts.fct_stop_events
        where agency = ? and route_id = ? and stop_id = ? and is_usable
          and (day_of_week <= 5) = ?
        order by abs(scheduled_s - ?), service_date desc limit 1""",
        [agency, route, stop, at.isoweekday() <= 5, seconds],
    ).df()
    if row.empty:
        raise ValueError(f"no past arrivals of route {route} at stop {stop}")
    holiday = con.execute(
        "select count(*) > 0 from staging.holidays where agency = ? and service_date = ?",
        [agency, at.date()],
    ).fetchone()[0]
    row = row.assign(day_of_week=at.isoweekday(), is_holiday=holiday, **weather)
    bundle = joblib.load(path)
    delay = bundle["model"].predict(build_matrix(row, bundle["history"], bundle["features"]))[0]
    scheduled = int(row["scheduled_s"][0])
    return {
        "scheduled": f"{scheduled // 3600 % 24:02d}:{scheduled % 3600 // 60:02d}",
        "delay_min": round(float(delay) / 60, 1),
    }
