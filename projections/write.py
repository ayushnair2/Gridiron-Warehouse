"""Write model output to NFL_ANALYTICS.PREDICTIONS, one snapshot per season and week.

A run replaces every row for its (season, as_of_week), whatever model version wrote
them, so a new model version supersedes the old one instead of sitting beside it:

  1. each table's rows go to a staging table first (that is DDL,
     and DDL in Snowflake commits any open transaction, so it must happen before 3)
  2. each target table is created from its staging table's shape if it doesn't exist, and
     gains any column the new rows have and it lacks (also DDL)
  3. one transaction deletes the week's old rows from every table and inserts the
     new ones; any failure rolls all of it back, so the old snapshot stays whole
"""

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[1] / "ingest"))
from db import DATABASE, write_table  # noqa: E402  (ingest/ is a script dir, not a package)


def _schema() -> str:
    """PREDICTIONS in production; PREDICTIONS_SCHEMA points a dev run at its own schema."""
    schema = os.environ.get("PREDICTIONS_SCHEMA", "PREDICTIONS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", schema):
        raise ValueError(f"PREDICTIONS_SCHEMA must be an unquoted identifier, got {schema!r}")
    return schema


SCHEMA = _schema()

# SQL reserved words can't be unquoted column names (Snowflake's loader runs unquoted)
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


def _match_columns(cur, table: str) -> None:
    """Published history sets a table's shape, so give it any column the new rows bring, and room for
    fractions where it only had whole numbers: an insert would round them without a word."""
    def columns(name):
        cur.execute("select upper(column_name), data_type from information_schema.columns "
                    f"where table_schema = '{SCHEMA}' and table_name = '{name}'")
        return dict(cur.fetchall())
    have = columns(table)
    for name, kind in columns(f"{table}_STAGE").items():
        if name not in have:
            cur.execute(f"alter table {DATABASE}.{SCHEMA}.{table} add column {name} {kind}")
        elif (have[name], kind) == ("BIGINT", "DOUBLE"):
            cur.execute(f"alter table {DATABASE}.{SCHEMA}.{table} alter column {name} set data type double")


def write_all(conn, tables: dict[str, pd.DataFrame], season: int, as_of_week: int,
              model_version: str) -> dict[str, int]:
    """Replace the (season, as_of_week) snapshot in every table, in one transaction."""
    run_ts = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    staged = {}
    for table, df in tables.items():
        if df is None or df.empty:
            continue
        rows = _prepare(df, season, as_of_week, model_version, run_ts)
        write_table(conn, rows, SCHEMA, f"{table}_STAGE", temp=True)
        staged[table] = list(rows.columns)

    cur = conn.cursor()
    for table in staged:
        cur.execute(f"create table if not exists {DATABASE}.{SCHEMA}.{table} "
                    f"as select * from {DATABASE}.{SCHEMA}.{table}_STAGE where false")
        _match_columns(cur, table)

    inserted = {}
    try:
        cur.execute("begin")
        for table, columns in staged.items():
            target, cols = f"{DATABASE}.{SCHEMA}.{table}", ", ".join(columns)
            # a second run in the same week no longer forecasts a game played since the first: that
            # forecast stays, or the only ones never scored would be the ones that could be
            again = f" and game_id in (select game_id from {target}_STAGE)" if table == "GAME_PREDICTIONS" else ""
            cur.execute(f"delete from {target} where season = %s and as_of_week = %s{again}", (season, as_of_week))
            cur.execute(f"insert into {target} ({cols}) select {cols} from {target}_STAGE")
            inserted[table] = cur.rowcount
        cur.execute("commit")
    except Exception:
        cur.execute("rollback")
        raise
    for table in staged:
        cur.execute(f"drop table {DATABASE}.{SCHEMA}.{table}_STAGE")
    return inserted
