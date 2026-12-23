import nflreadpy as nfl
import polars as pl
from snowflake.connector.pandas_tools import write_pandas
from db import connect

# through the current season, resolved at runtime so a weekly run picks up the season
# in progress; nflreadpy rolls over on the Thursday after Labor Day (kickoff)
SEASONS = list(range(2014, nfl.get_current_season() + 1))

DATABASE, SCHEMA = "NFL_ANALYTICS", "RAW"
TABLES = ["PBP", "PLAYER_STATS", "ROSTERS", "SCHEDULES"]
# every source loads here first; RAW.<table> is only replaced once all four have
# loaded and their row counts check out, so a failed run leaves RAW untouched
STAGING_SUFFIX = "__LOADING"


def staging(table):
    return f"{table}{STAGING_SUFFIX}"


def write(conn, df, table_name, overwrite=True, **kwargs):
    # a String column that is all-null in this batch converts to object-of-None, which
    # Snowflake types as NUMBER; carry Polars' String dtype through so it lands as TEXT
    str_cols = [c for c, t in zip(df.columns, df.dtypes) if t == pl.String]
    pdf = df.to_pandas()
    pdf[str_cols] = pdf[str_cols].astype("string")

    success, nchunks, nrows, _ = write_pandas(
        conn,
        pdf,
        table_name=table_name,
        database=DATABASE,
        schema=SCHEMA,
        auto_create_table=True,
        overwrite=overwrite,
        # unquoted so Snowflake uppercases columns and dbt can reference them without quotes
        quote_identifiers=False,
        **kwargs,
    )
    print(f"{table_name}: success={success} nrows={nrows}")
    return nrows


def load_pbp(conn):
    total = 0
    for season in SEASONS:
        # overwrite on the first season only, append after: the first write clears any
        # staging table a failed earlier run left behind
        total += write(
            conn,
            nfl.load_pbp([season]),
            staging("PBP"),
            overwrite=(season == SEASONS[0]),
        )
        print(f"  PBP {season} done, running total={total}")
    print(f"PBP: total nrows={total}")
    return total


def load_player_stats(conn):
    return write(conn, nfl.load_player_stats(SEASONS), staging("PLAYER_STATS"))


def load_rosters(conn):
    return write(conn, nfl.load_rosters(SEASONS), staging("ROSTERS"), use_logical_type=True)


def load_schedules(conn):
    return write(conn, nfl.load_schedules(SEASONS), staging("SCHEDULES"))


def verify(cur, expected):
    """Every staging table must hold exactly the rows its loader reported writing."""
    for table, rows in expected.items():
        cur.execute(f"select count(*) from {DATABASE}.{SCHEMA}.{staging(table)}")
        found = cur.fetchone()[0]
        if rows <= 0 or found != rows:
            raise RuntimeError(f"{staging(table)} has {found} rows, expected {rows}; RAW left unchanged")


def columns(cur, table):
    cur.execute(
        f"select column_name, data_type from {DATABASE}.INFORMATION_SCHEMA.COLUMNS "
        f"where table_schema = '{SCHEMA}' and table_name = '{table}'"
    )
    return dict(cur.fetchall())


def check_columns(cur, tables):
    """A staging table may add columns but not drop or retype one the live table has.

    dbt reads these columns by name; a dropped column or a type change (the sparse
    string columns once landed as NUMBER) would break the marts after the swap.
    """
    for table in tables:
        live, new = columns(cur, table), columns(cur, staging(table))
        if not live:
            continue  # first load: nothing to compare against
        missing = sorted(set(live) - set(new))
        changed = sorted(c for c in set(live) & set(new) if live[c] != new[c])
        if missing or changed:
            detail = [f"missing {missing}"] if missing else []
            detail += [f"{c}: {live[c]} -> {new[c]}" for c in changed]
            raise RuntimeError(f"{staging(table)} schema differs from {table} ({'; '.join(detail)}); "
                               "RAW left unchanged")
        added = sorted(set(new) - set(live))
        if added:
            print(f"{table}: {len(added)} new column(s): {added}")


def publish(cur, tables):
    """Swap each staging table into place. SWAP WITH is atomic per table.

    After the swap the staging name holds the previous data, which is then dropped.
    On the very first run there is nothing to swap with, so the table is renamed.
    """
    cur.execute(f"show tables in schema {DATABASE}.{SCHEMA}")
    existing = {row[1] for row in cur.fetchall()}
    for table in tables:
        target, stage = f"{DATABASE}.{SCHEMA}.{table}", f"{DATABASE}.{SCHEMA}.{staging(table)}"
        if table in existing:
            cur.execute(f"alter table {target} swap with {stage}")
            cur.execute(f"drop table {stage}")
        else:
            cur.execute(f"alter table {stage} rename to {target}")
        print(f"{table}: published")


if __name__ == "__main__":
    conn = connect()
    try:
        expected = {
            "PBP": load_pbp(conn),
            "PLAYER_STATS": load_player_stats(conn),
            "ROSTERS": load_rosters(conn),
            "SCHEDULES": load_schedules(conn),
        }
        cur = conn.cursor()
        # both checks run on all four tables before any swap; a failure raises, so the
        # process exits non-zero and RAW keeps last week's data
        verify(cur, expected)
        check_columns(cur, TABLES)
        publish(cur, TABLES)
    finally:
        conn.close()
