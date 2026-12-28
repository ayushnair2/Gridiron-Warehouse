FROM astrocrpublic.azurecr.io/runtime:3.3-7

# where every step finds the warehouse (ingest/db.py, dbt/gridiron/profiles.yml)
ENV DUCKDB_PATH=/usr/local/airflow/data/nfl_analytics.duckdb
