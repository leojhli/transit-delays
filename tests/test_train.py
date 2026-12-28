from datetime import date, timedelta

import duckdb
import numpy as np
import pandas as pd
import pytest

from transit_delays import train


def days(n):
    return [date(2026, 11, 8) + timedelta(days=i) for i in range(n)]


@pytest.mark.parametrize("n", [14, 20, 49, 100])
def test_split_uses_every_day_once_and_in_order(n):
    s = train.split_dates(days(n)[::-1])
    assert s.history + s.train + s.valid + s.test == days(n)
    assert all([s.history, s.train, s.valid, s.test])


def test_split_refuses_too_little_data():
    with pytest.raises(train.NotEnoughData, match="3 days"):
        train.split_dates(days(3))


def frame(**overrides):
    base = {
        "route_id": ["1", "1", "2"],
        "direction_id": [0, 0, 1],
        "stop_id": ["A", "A", "B"],
        "hour_local": [8, 8, 17],
        "delay_s": [60.0, 120.0, 600.0],
        "bus_delay_s": [30.0, np.nan, 500.0],
    }
    return pd.DataFrame(base | overrides)


def cells():
    return frame().rename(columns={"delay_s": "delay_sum"}).assign(n=1)


def baselines():
    con = duckdb.connect()
    con.register("past", frame())
    return train.Baselines(con, "past", [])


def test_history_falls_back_when_a_group_is_new():
    tables = train.fit_history(cells())
    new_stop = train.add_period(frame(stop_id=["Z", "Z", "Z"]))
    got = train.lookup(new_stop, tables, "hist_route_stop")
    assert got == pytest.approx(train.lookup(new_stop, tables, "hist_route"))
    new_route = train.add_period(frame(route_id=["9", "9", "9"]))
    got = train.lookup(new_route, tables, "hist_route_stop_period")
    assert got == pytest.approx([tables["overall"]] * 3)


def test_small_groups_are_pulled_towards_the_average():
    tables = train.fit_history(cells())
    route_2 = tables["hist_route"].set_index("route_id")["hist_route"]["2"]
    assert tables["overall"] < route_2 < 600


def test_baselines():
    b = baselines()
    p = b.predict(frame(route_id=["1", "9", "2"]))
    assert p["route average"] == pytest.approx([90, 120, 600])  # unknown route: overall median
    assert p["bus stays as late as now"][[0, 2]] == pytest.approx([30, 500])
    assert not np.isnan(p["bus stays as late as now"]).any()


def test_improvement_range_brackets_the_real_improvement():
    rng = np.random.default_rng(0)
    d = np.repeat(np.arange(14), 500)
    actual = rng.normal(0, 100, d.size)
    low, high = train.improvement_range(d, actual, actual * 0.2, np.zeros(d.size))
    assert low <= 20.0 <= high
