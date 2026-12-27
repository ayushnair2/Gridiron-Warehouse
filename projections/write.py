"""Write model output to NFL_ANALYTICS.PREDICTIONS, one snapshot per season and week.

A run replaces every row for its (season, as_of_week), whatever model version wrote
them, so a new model version supersedes the old one instead of sitting beside it:

  1. each table's rows go to a session temp table first (write_pandas issues DDL,
     and DDL in Snowflake commits any open transaction, so it must happen before 3)
  2. each target table is created from its temp table's shape if it doesn't exist, and
     gains any column the new rows have and it lacks (also DDL). Older rows read null there
  3. one transaction deletes the week's old rows from every table and inserts the
     new ones; any failure rolls all of it back, so the old snapshot stays whole
"""

import os
import re
from datetime import datetime, timezone

import pandas as pd
from snowflake.connector.pandas_tools import write_pandas


def _schema() -> str:
    """PREDICTIONS in production; PREDICTIONS_SCHEMA points a dev run at its own schema."""
    schema = os.environ.get("PREDICTIONS_SCHEMA", "PREDICTIONS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", schema):
        raise ValueError(f"PREDICTIONS_SCHEMA must be an unquoted Snowflake identifier, got {schema!r}")
    return schema


DATABASE, SCHEMA = "NFL_ANALYTICS", _schema()
KEYS = ["season", "as_of_week"]

# SQL reserved words can't be unquoted column names (write_pandas runs unquoted)
RENAMES = {"group": "position_group", "rank": "race_rank"}


def _prepare(df: pd.DataFrame, season: int, as_of_week: int, model_version: str,
             run_ts: datetime) -> pd.DataFrame:
    out = df.rename(columns=RENAMES).copy()
    out["season"] = season
    out["as_of_week"] = as_of_week
    out["model_version"] = model_version
    out["run_ts"] = run_ts
    out.columns = [c.upper() for c in out.columns]
    return out.reset_index(drop=True)


def _add_missing_columns(cur, target: str) -> None:
    """The insert names its columns, so a new one has to exist in the target first."""
    def columns(table):
        cur.execute(f"desc table {table}")
        return {name: kind for name, kind, *_ in cur.fetchall()}

    have = columns(target)
    for name, kind in columns(f"{target}_STAGE").items():
        if name not in have:
            cur.execute(f"alter table {target} add column {name} {kind}")


def write_all(conn, tables: dict[str, pd.DataFrame], season: int, as_of_week: int,
              model_version: str) -> dict[str, int]:
    """Replace the (season, as_of_week) snapshot in every table, in one transaction."""
    run_ts = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    staged = {}
    for table, df in tables.items():
        if df is None or df.empty:
            continue
        rows = _prepare(df, season, as_of_week, model_version, run_ts)
        write_pandas(conn, rows, table_name=f"{table}_STAGE", database=DATABASE, schema=SCHEMA,
                     auto_create_table=True, overwrite=True, quote_identifiers=False,
                     table_type="temp", use_logical_type=True)
        staged[table] = list(rows.columns)

    cur = conn.cursor()
    for table in staged:
        target = f"{DATABASE}.{SCHEMA}.{table}"
        cur.execute(f"create table if not exists {target} like {target}_STAGE")
        _add_missing_columns(cur, target)

    inserted = {}
    try:
        cur.execute("begin")
        for table, columns in staged.items():
            target, cols = f"{DATABASE}.{SCHEMA}.{table}", ", ".join(columns)
            cur.execute(f"delete from {target} where season = %s and as_of_week = %s",
                        (season, as_of_week))
            cur.execute(f"insert into {target} ({cols}) select {cols} from {target}_STAGE")
            inserted[table] = cur.rowcount
        cur.execute("commit")
    except Exception:
        cur.execute("rollback")
        raise
    return inserted
