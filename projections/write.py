"""Write model output to NFL_ANALYTICS.PREDICTIONS, one replaceable snapshot per run.

A snapshot is keyed by (season, as_of_week, model_version). Rerunning the same
snapshot replaces its rows instead of adding a second copy:

  1. rows go to a session temp table first (write_pandas issues DDL, and DDL in
     Snowflake commits any open transaction, so it must happen before step 3)
  2. the target table is created from the temp table's shape if it doesn't exist
  3. one transaction deletes the snapshot's old rows and inserts the new ones
"""

from datetime import datetime, timezone

import pandas as pd
from snowflake.connector.pandas_tools import write_pandas

DATABASE, SCHEMA = "NFL_ANALYTICS", "PREDICTIONS"
KEYS = ["season", "as_of_week", "model_version"]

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


def write_snapshot(conn, table: str, df: pd.DataFrame, season: int, as_of_week: int,
                   model_version: str, run_ts: datetime | None = None) -> int:
    run_ts = run_ts or datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    rows = _prepare(df, season, as_of_week, model_version, run_ts)
    stage = f"{table}_STAGE"
    target = f"{DATABASE}.{SCHEMA}.{table}"
    cur = conn.cursor()

    write_pandas(conn, rows, table_name=stage, database=DATABASE, schema=SCHEMA,
                 auto_create_table=True, overwrite=True, quote_identifiers=False,
                 table_type="temp", use_logical_type=True)
    cur.execute(f"create table if not exists {target} like {DATABASE}.{SCHEMA}.{stage}")

    cols = ", ".join(rows.columns)
    try:
        cur.execute("begin")
        cur.execute(f"delete from {target} where season = %s and as_of_week = %s and model_version = %s",
                    (season, as_of_week, model_version))
        cur.execute(f"insert into {target} ({cols}) select {cols} from {DATABASE}.{SCHEMA}.{stage}")
        inserted = cur.rowcount
        cur.execute("commit")
    except Exception:
        cur.execute("rollback")
        raise
    return inserted


def write_all(conn, tables: dict[str, pd.DataFrame], season: int, as_of_week: int,
              model_version: str) -> dict[str, int]:
    """Write several tables under one snapshot key and one run timestamp."""
    run_ts = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    return {name: write_snapshot(conn, name, df, season, as_of_week, model_version, run_ts)
            for name, df in tables.items() if df is not None and not df.empty}
