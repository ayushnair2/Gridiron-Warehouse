FROM astrocrpublic.azurecr.io/runtime:3.3-7

# the graphics of the week run the dashboard's own code (snapshot/export.py), so its pinned packages
# go in a separate environment where they can't disturb Airflow's. a failed install fails the build,
# as it does for Airflow's packages: that is seen at once, and before anything touches the data
COPY dashboard/requirements.txt /tmp/dashboard-requirements.txt
RUN python -m venv /usr/local/airflow/dashboard_venv \
    && /usr/local/airflow/dashboard_venv/bin/pip install --quiet --no-cache-dir --retries 10 --timeout 60 -r /tmp/dashboard-requirements.txt
ENV GRIDIRON_DASHBOARD_PYTHON=/usr/local/airflow/dashboard_venv/bin/python

# where every step finds the warehouse (ingest/db.py, dbt/gridiron/profiles.yml)
ENV DUCKDB_PATH=/usr/local/airflow/data/nfl_analytics.duckdb
# the models are thousands of small regressions: one thread each beats four waiting for each other
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
