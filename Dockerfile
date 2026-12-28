FROM apache/airflow:3.4.1-python3.12

USER root
RUN mkdir -p /opt/transit /opt/project /opt/dbt && chown -R airflow:0 /opt/transit /opt/project /opt/dbt \
    && chmod -R g+w /opt/dbt
USER airflow

# The project gets its own environment, so its packages can never clash with Airflow's.
COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /usr/local/bin/uv
WORKDIR /opt/project
COPY --chown=airflow:0 pyproject.toml uv.lock README.md ./
COPY --chown=airflow:0 src ./src
ENV UV_PROJECT_ENVIRONMENT=/opt/transit UV_LINK_MODE=copy
RUN uv sync --frozen --no-dev --python 3.12
COPY --chown=airflow:0 dbt ./dbt
COPY --chown=airflow:0 airflow/dags /opt/airflow/dags

ENV TRANSIT_PROJECT_DIR=/opt/project \
    TRANSIT_DATA_DIR=/opt/project/data \
    TRANSIT_DB=/opt/project/data/transit.duckdb \
    TRANSIT_BIN=/opt/transit/bin \
    DBT_TARGET_PATH=/opt/dbt/target \
    DBT_LOG_PATH=/opt/dbt/logs
