from datetime import datetime

from airflow.sdk import DAG
from airflow.providers.standard.operators.bash import BashOperator

DBT_PROJECT_DIR = "/usr/local/airflow/dbt_project"

default_args = {
    "owner": "ayush",
    "retries": 0,
    "depends_on_past": False,
}

with DAG(
    dag_id="gridiron_pipeline",
    description="Weekly nflverse ELT: load raw, build and test dbt models, project players and award races, export the public snapshot",
    # Tuesday 09:00 — after Monday night games have settled into the nflverse feed
    schedule="0 9 * * 2",
    start_date=datetime(2024, 1, 1),
    catchup=False,
    # one run at a time: two ingests would race on the same staging tables
    max_active_runs=1,
    default_args=default_args,
    tags=["gridiron", "elt"],
) as dag:

    # replaces this season and last, plus any season RAW is missing. INGEST_FULL_REFRESH=true
    # in the environment reloads every season since 1999
    ingest = BashOperator(
        task_id="ingest",
        bash_command="python /usr/local/airflow/ingest/load_raw.py",
    )

    # dbt build runs each model's tests before building its dependents, so a failed
    # test skips everything downstream and those marts keep their last good version
    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"cd {DBT_PROJECT_DIR} && dbt deps && dbt build",
    )

    # runs only if every dbt test passed, so models never train on marts that failed;
    # writes one replaceable snapshot per (season, week, model version)
    project = BashOperator(
        task_id="project",
        bash_command="cd /usr/local/airflow && python -m projections.run --write --out /tmp/projections_out",
    )

    # runs only if ingest, dbt_build and project all succeeded (the default all_success
    # rule on a chain): the public snapshot is never cut from a half-finished week.
    # writes parquet plus a manifest for the workflow's publish job to upload
    export = BashOperator(
        task_id="export",
        bash_command="python /usr/local/airflow/snapshot/export.py --out /usr/local/airflow/export",
    )

    ingest >> dbt_build >> project >> export
