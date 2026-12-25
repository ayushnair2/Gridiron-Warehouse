"""Load nflverse data into RAW: play-by-play, player stats, rosters, schedules, snap counts,
coverage and pressure stats, injury reports, players and draft picks.

    python ingest/load_raw.py                  # weekly: replace this season and last
    python ingest/load_raw.py --full-refresh   # reload every season since 1999

A season finishes changing soon after it ends, so a weekly run downloads only the
current and previous seasons. Any season a table is missing is added to that table's
batch, which makes the first run a backfill with no special case. nflverse does revise old seasons
occasionally; --full-refresh (or INGEST_FULL_REFRESH=true) picks those up.

Publishing is atomic across all the tables: the batch lands in staging tables, is
checked, and then one transaction deletes each table's loaded seasons from RAW and inserts the
new rows. A failure at any point leaves RAW as it was.
"""

import argparse
import os
import re

import nflreadpy as nfl
import polars as pl
from nflreadpy.downloader import get_downloader
from snowflake.connector.pandas_tools import write_pandas
from db import connect

FIRST_SEASON = 1999  # the first season nflverse has play-by-play for
# resolved at runtime so a weekly run picks up the season in progress; nflreadpy rolls
# over on the Thursday after Labor Day (kickoff)
CURRENT_SEASON = nfl.get_current_season()
ALL_SEASONS = list(range(FIRST_SEASON, CURRENT_SEASON + 1))


def _schema():
    """RAW in production; SNOWFLAKE_SCHEMA points a dev run at its own schema."""
    schema = os.environ.get("SNOWFLAKE_SCHEMA", "RAW")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", schema):
        raise ValueError(f"SNOWFLAKE_SCHEMA must be an unquoted Snowflake identifier, got {schema!r}")
    return schema


DATABASE, SCHEMA = "NFL_ANALYTICS", _schema()
# table -> the first season nflverse has it for, measured from the files (docs/datasets.md)
SEASON_TABLES = {"PBP": 1999, "PLAYER_STATS": 1999, "ROSTERS": 1999, "SCHEDULES": 1999,
                 "SNAP_COUNTS": 2012, "PFR_DEFENSE": 2018, "INJURIES": 2009}
# published some days after the games, so in week 1 the new season may not exist yet. RAW
# then keeps what it has; every other season is still required
LATE_TABLES = {"SNAP_COUNTS", "PFR_DEFENSE", "INJURIES"}
# small, and replaced whole every run
WHOLE_TABLES = ["PLAYERS", "DRAFT_PICKS"]
TABLES = [*SEASON_TABLES, *WHOLE_TABLES]
# every source loads here first; RAW is only touched once all of them have loaded and
# passed their checks
STAGING_SUFFIX = "__LOADING"

# these roster columns are text in some seasons and integers in others. fixed types, so
# a two-season batch lands with the same types as a full load
ROSTER_TYPES = {"jersey_number": pl.String, "draft_number": pl.String, "height": pl.Float64}


def staging(table):
    return f"{table}{STAGING_SUFFIX}"


def seasons_to_load(live_seasons, full_refresh):
    """{table: seasons}: this season, last season, and any the table doesn't hold yet."""
    batch = {}
    for table, first in SEASON_TABLES.items():
        every = range(first, CURRENT_SEASON + 1)
        held = set() if full_refresh else set(live_seasons[table])
        batch[table] = [s for s in every if s >= CURRENT_SEASON - 1 or s not in held]
    return batch


def live_seasons(cur):
    """Seasons held by each RAW table; empty for a table that doesn't exist yet."""
    existing = existing_tables(cur)
    held = {}
    for table in SEASON_TABLES:
        held[table] = []
        if table in existing:
            cur.execute(f"select distinct season from {DATABASE}.{SCHEMA}.{table}")
            held[table] = sorted(int(r[0]) for r in cur.fetchall())
    return held


def existing_tables(cur):
    cur.execute(f"show tables in schema {DATABASE}.{SCHEMA}")
    return {row[1] for row in cur.fetchall()}


def write(conn, df, table_name, overwrite=True, **kwargs):
    # a String column that is all-null in this batch converts to object-of-None, which
    # Snowflake types as NUMBER; carry Polars' String dtype through so it lands as TEXT
    str_cols = [c for c, t in zip(df.columns, df.dtypes) if t == pl.String]
    # nullable integers for the same reason: a plain integer column turns to float when the
    # batch holds a null, so its type would depend on which seasons were loaded
    int_cols = [c for c, t in zip(df.columns, df.dtypes) if t.is_integer()]
    pdf = df.to_pandas()
    pdf[str_cols] = pdf[str_cols].astype("string")
    pdf[int_cols] = pdf[int_cols].astype("Int64")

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


def load_pbp(conn, seasons):
    total = 0
    # newest first: the first write creates the staging table, so a column nflverse adds
    # mid-season exists there, and older seasons without it append as null
    newest_first = sorted(seasons, reverse=True)
    for season in newest_first:
        # overwrite on the first write only, append after: it clears any staging table a
        # failed earlier run left behind
        total += write(
            conn,
            nfl.load_pbp([season]),
            staging("PBP"),
            overwrite=(season == newest_first[0]),
        )
        print(f"  PBP {season} done, running total={total}")
    print(f"PBP: total nrows={total}")
    return total


def load_player_stats(conn, seasons):
    return write(conn, nfl.load_player_stats(seasons), staging("PLAYER_STATS"))


def roster_types(df):
    return df.with_columns(pl.col(c).cast(t) for c, t in ROSTER_TYPES.items() if c in df.columns)


def load_rosters(conn, seasons):
    # typed per season before concatenating, so the result doesn't depend on which
    # seasons are in the batch
    df = pl.concat([roster_types(nfl.load_rosters([s])) for s in seasons], how="diagonal_relaxed")
    return write(conn, df, staging("ROSTERS"), use_logical_type=True)


def load_schedules(conn, seasons):
    return write(conn, nfl.load_schedules(seasons), staging("SCHEDULES"))


def load_late(conn, table, seasons, read):
    """A table in LATE_TABLES: one file per season, and the current one may not exist yet."""
    frames = []
    for season in seasons:
        try:
            frames.append(read(season).with_columns(pl.col("season", "week").cast(pl.Int32)))
        except ConnectionError as err:
            if season != CURRENT_SEASON or "404" not in str(err):
                raise
            print(f"{table}: nflverse has no {season} file yet, keeping what {SCHEMA} holds")
    return write(conn, pl.concat(frames, how="diagonal_relaxed"), staging(table), use_logical_type=True)


def read_snap_counts(season):
    # load_snap_counts() reads snap_counts_{season}, which is empty for 2012 and has no gsis
    # ids. this file, in the same release, has both
    return get_downloader().download("nflverse-data", f"snap_counts/snap_counts_new_{season}")


def read_pfr_defense(season):
    return nfl.load_pfr_advstats([season], stat_type="def", summary_level="week")


# in only some of the season files: date_modified to 2024, season_type from 2025
INJURY_COLUMNS = {"date_modified": pl.Datetime("us", "UTC"), "season_type": pl.String}


def read_injuries(season):
    # every season gets both, so a two-season batch has the same columns as a full load
    df = nfl.load_injuries([season])
    return df.with_columns((pl.col(c) if c in df.columns else pl.lit(None)).cast(t).alias(c)
                           for c, t in INJURY_COLUMNS.items())


def load_players(conn):
    return write(conn, nfl.load_players(), staging("PLAYERS"))


def load_draft_picks(conn):
    # `to`, the last season played, is a reserved word in Snowflake
    return write(conn, nfl.load_draft_picks(True).rename({"to": "last_season"}), staging("DRAFT_PICKS"))


def verify(cur, expected, batch):
    """Every staging table must hold exactly the rows its loader reported writing, and
    every season of its batch: publishing deletes a season before inserting it,
    so a season the source returned nothing for would otherwise vanish.

    Returns the seasons each table will replace: its batch, less a current season a late
    table doesn't have yet."""
    replace = {}
    for table, rows in expected.items():
        cur.execute(f"select count(*) from {DATABASE}.{SCHEMA}.{staging(table)}")
        found = cur.fetchone()[0]
        if rows <= 0 or found != rows:
            raise RuntimeError(f"{staging(table)} has {found} rows, expected {rows}; RAW left unchanged")
        if table in WHOLE_TABLES:
            continue
        cur.execute(f"select distinct season from {DATABASE}.{SCHEMA}.{staging(table)}")
        staged = {int(r[0]) for r in cur.fetchall()}
        gone = set(batch[table]) - staged
        if table in LATE_TABLES:
            gone -= {CURRENT_SEASON}
        if gone:
            raise RuntimeError(f"{staging(table)} has no rows for {sorted(gone)}; RAW left unchanged")
        replace[table] = sorted(staged)
    return replace


def columns(cur, table):
    cur.execute(
        f"select column_name, data_type from {DATABASE}.INFORMATION_SCHEMA.COLUMNS "
        f"where table_schema = '{SCHEMA}' and table_name = '{table}'"
    )
    return dict(cur.fetchall())


def check_columns(cur, tables):
    """A staging table may add columns but not drop or retype one the live table has.

    dbt reads these columns by name; a dropped column or a type change (the sparse
    string columns once landed as NUMBER) would break the marts. Returns the added
    columns per table.
    """
    added = {}
    for table in tables:
        live, new = columns(cur, table), columns(cur, staging(table))
        if not live:
            continue  # first load: nothing to compare against
        missing = sorted(set(live) - set(new))
        # whole numbers into a FLOAT column lose nothing; every other type change stops the run
        changed = sorted(c for c in set(live) & set(new)
                         if live[c] != new[c] and (live[c], new[c]) != ("FLOAT", "NUMBER"))
        if missing or changed:
            detail = [f"missing {missing}"] if missing else []
            detail += [f"{c}: {live[c]} -> {new[c]}" for c in changed]
            raise RuntimeError(f"{staging(table)} schema differs from {table} ({'; '.join(detail)}); "
                               "RAW left unchanged")
        added[table] = {c: new[c] for c in sorted(set(new) - set(live))}
        if added[table]:
            print(f"{table}: {len(added[table])} new column(s): {list(added[table])}")
    return added


def publish(cur, tables, replace, added=None):
    """Replace the loaded seasons (`replace`, per table) in every table, in one transaction.

    DDL commits an open transaction in Snowflake, so creating a table on the first ever
    load and adding a new source column both happen before it starts. Neither changes a
    row that's already there.
    """
    existing = existing_tables(cur)
    for table in tables:
        target = f"{DATABASE}.{SCHEMA}.{table}"
        if table not in existing:
            cur.execute(f"create table {target} like {DATABASE}.{SCHEMA}.{staging(table)}")
        for column, dtype in (added or {}).get(table, {}).items():
            cur.execute(f"alter table {target} add column {column} {dtype}")

    names = {table: ", ".join(sorted(columns(cur, staging(table)))) for table in tables}
    try:
        cur.execute("begin")
        for table in tables:
            target = f"{DATABASE}.{SCHEMA}.{table}"
            where = ("" if table in WHOLE_TABLES
                     else f" where season in ({', '.join(str(int(s)) for s in replace[table])})")
            cur.execute(f"delete from {target}{where}")
            cur.execute(f"insert into {target} ({names[table]}) "
                        f"select {names[table]} from {DATABASE}.{SCHEMA}.{staging(table)}")
        cur.execute("commit")
    except Exception:
        cur.execute("rollback")
        raise
    for table in tables:
        cur.execute(f"drop table {DATABASE}.{SCHEMA}.{staging(table)}")
        print(f"{table}: published")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--full-refresh", action="store_true",
                        default=os.environ.get("INGEST_FULL_REFRESH", "").lower() == "true",
                        help="reload every season since 1999")
    args = parser.parse_args()
    # the default in-memory cache would hold every downloaded season until the end
    nfl.config.update_config(cache_mode="off")

    conn = connect()
    try:
        cur = conn.cursor()
        batch = seasons_to_load(live_seasons(cur), args.full_refresh)
        print(f"{SCHEMA}: loading{' (full refresh)' if args.full_refresh else ''}")
        for table, seasons in batch.items():
            print(f"  {table}: {len(seasons)} season(s), {seasons[0]}-{seasons[-1]}")
        expected = {
            "PBP": load_pbp(conn, batch["PBP"]),
            "PLAYER_STATS": load_player_stats(conn, batch["PLAYER_STATS"]),
            "ROSTERS": load_rosters(conn, batch["ROSTERS"]),
            "SCHEDULES": load_schedules(conn, batch["SCHEDULES"]),
            "SNAP_COUNTS": load_late(conn, "SNAP_COUNTS", batch["SNAP_COUNTS"], read_snap_counts),
            "PFR_DEFENSE": load_late(conn, "PFR_DEFENSE", batch["PFR_DEFENSE"], read_pfr_defense),
            "INJURIES": load_late(conn, "INJURIES", batch["INJURIES"], read_injuries),
            "PLAYERS": load_players(conn),
            "DRAFT_PICKS": load_draft_picks(conn),
        }
        # every check runs on every table before any row is published; a failure
        # raises, so the process exits non-zero and RAW keeps last week's data
        replace = verify(cur, expected, batch)
        publish(cur, TABLES, replace, check_columns(cur, TABLES))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
