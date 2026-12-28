"""Schedules for everything except collection.

Collection polls every 30 seconds, all day. Airflow is built for jobs that start and finish, so
the collector runs as its own service (see docker-compose.yml) and leaves files for these DAGs.
"""

import os
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

TRANSIT = os.environ.get("TRANSIT_BIN", "/opt/transit/bin")
PROJECT = os.environ.get("TRANSIT_PROJECT_DIR", "/opt/project")
DBT_ARGS = f"--project-dir {PROJECT}/dbt --profiles-dir {PROJECT}/dbt"

# DuckDB allows one writer at a time. Every task shares this one-slot pool, so tasks from the
# two DAGs wait for each other instead of failing on a locked file.
POOL = "duckdb"

default_args = {
    "pool": POOL,
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
    "execution_timeout": timedelta(minutes=30),
}


def task(task_id: str, command: str, **kwargs) -> BashOperator:
    return BashOperator(task_id=task_id, bash_command=f"{TRANSIT}/{command}", **kwargs)


with DAG(
    dag_id="transit_hourly",
    description="Load new snapshots, rebuild the models, test the data, refresh the dashboard",
    schedule="10 * * * *",
    start_date=datetime(2026, 12, 27),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["transit"],
):
    load = task("load_snapshots", "transit load")
    weather = task("refresh_weather", "transit weather --days 14")
    build = task("dbt_build", f"dbt build {DBT_ARGS}")
    dashboard = task("build_dashboard", "transit dashboard")
    # Fails when the newest live data is over 24 hours old, so a dead collector gets noticed.
    # Runs even when an earlier step failed.
    fresh = task(
        "check_feed_is_fresh",
        f"dbt source freshness {DBT_ARGS}",
        trigger_rule="all_done",
        retries=0,
    )
    load >> weather >> build >> dashboard
    load >> fresh

with DAG(
    dag_id="transit_daily",
    description="Pick up timetable changes and retrain the models",
    schedule="30 4 * * *",
    start_date=datetime(2026, 12, 27),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["transit"],
):
    timetable = task("refresh_timetable", "transit static")
    train = task("train_models", "transit train", execution_timeout=timedelta(hours=1))
    timetable >> train
