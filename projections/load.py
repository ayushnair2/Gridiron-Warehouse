"""Read the inputs the models need. Nothing here transforms data beyond a SELECT.

Two sources share one interface so the model code never knows which it got:
Snowflake (the default) or a directory of parquet files written by `cache()`.
Set PROJECTIONS_DATA_DIR to read from parquet instead of Snowflake.
"""

import os
import re
import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]

PLAYER_GAMES_SQL = """
    select
        player_id, player_name, season, week, season_type, team, game_id,
        coalesce(pass_attempts, 0) as dropbacks,
        coalesce(sacks, 0) as sacks,
        coalesce(passing_yards, 0) as passing_yards,
        coalesce(passing_tds, 0) as passing_tds,
        coalesce(passing_epa, 0) as passing_epa,
        coalesce(carries, 0) as carries,
        coalesce(rushing_yards, 0) as rushing_yards,
        coalesce(rushing_tds, 0) as rushing_tds,
        coalesce(rushing_epa, 0) as rushing_epa,
        coalesce(targets, 0) as targets,
        coalesce(receptions, 0) as receptions,
        coalesce(receiving_yards, 0) as receiving_yards,
        coalesce(receiving_tds, 0) as receiving_tds,
        coalesce(receiving_epa, 0) as receiving_epa
    from NFL_ANALYTICS.ANALYTICS.FCT_PLAYER_GAME
    where season_type = 'REG'
"""

# rosters carry several rows per player-season (by week); keep the most common
# position, breaking ties toward the later row. 1999-2001 rosters have no rookie year,
# so it falls back to the players table
ROSTERS_SQL = """
    select
        r.gsis_id as player_id,
        r.season,
        r.position,
        max(r.full_name) as full_name,
        coalesce(max(r.rookie_year), max(p.rookie_season)) as rookie_year,
        max(r.entry_year) as entry_year,
        max(r.years_exp) as years_exp
    from NFL_ANALYTICS.ANALYTICS.STG_ROSTERS as r
    left join NFL_ANALYTICS.ANALYTICS.STG_PLAYERS as p on p.gsis_id = r.gsis_id
    where r.gsis_id is not null
    group by r.gsis_id, r.season, r.position
    qualify row_number() over (
        partition by r.gsis_id, r.season
        order by count(*) desc, max(r.week) desc nulls last, r.position
    ) = 1
"""

SCHEDULES_SQL = """
    select game_id, season, week, game_type, home_team, away_team,
           home_score, away_score, location, home_rest, away_rest,
           spread_line, home_moneyline, away_moneyline
    from NFL_ANALYTICS.ANALYTICS.STG_SCHEDULES
"""

# schedules keep a relocated team's code from that season; the facts back-apply the
# current code. Without this, remaining-games counts for those teams would be zero.
TEAM_CODE_MAP = {"OAK": "LV", "SD": "LAC", "STL": "LA"}

# the dbt seed of AP award winners (dbt/gridiron/seeds/award_winners.csv)
AWARD_WINNERS_SQL = """
    select season, award, player_id, player_name, position, team
    from NFL_ANALYTICS.ANALYTICS.AWARD_WINNERS
    where award in ('MVP', 'OPOY', 'OROY', 'DPOY', 'DROY')
"""

# offence per team and game; a team's defence is its opponent's row
TEAM_GAMES_SQL = """
    select game_id, team, plays, total_epa
    from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME
"""

DEFENDER_GAMES_SQL = """
    select player_id, season, week, team, has_stat, sacks, interceptions,
           forced_fumbles, tackles, passes_defended, defensive_tds
    from NFL_ANALYTICS.ANALYTICS.FCT_DEFENDER_GAME
    where season_type = 'REG'
"""

TABLES = {
    "player_games": PLAYER_GAMES_SQL,
    "rosters": ROSTERS_SQL,
    "schedules": SCHEDULES_SQL,
    "team_games": TEAM_GAMES_SQL,
    "defender_games": DEFENDER_GAMES_SQL,
    "award_winners": AWARD_WINNERS_SQL,
}


def _connect():
    sys.path.append(str(REPO_ROOT / "ingest"))
    from db import connect  # noqa: E402  (ingest/ is a script dir, not a package)

    return connect()


def _schema() -> str:
    """The schema dbt built into (DBT_SCHEMA), so a dev build is read by the models too."""
    schema = os.environ.get("DBT_SCHEMA", "ANALYTICS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", schema):
        raise ValueError(f"DBT_SCHEMA must be an unquoted Snowflake identifier, got {schema!r}")
    return schema


def _read_snowflake(name: str) -> pd.DataFrame:
    conn = _connect()
    try:
        sql = TABLES[name].replace("NFL_ANALYTICS.ANALYTICS.", f"NFL_ANALYTICS.{_schema()}.")
        df = conn.cursor().execute(sql).fetch_pandas_all()
    finally:
        conn.close()
    df.columns = [c.lower() for c in df.columns]
    return df


def _check_rookie_years(rosters: pd.DataFrame) -> None:
    """Fail on a cache written before the players fallback: its 1999-2001 seasons would
    silently have no rookies, so no rookie award field."""
    missing = rosters["rookie_year"].isna().groupby(rosters["season"]).mean()
    bad = missing[missing > 0.5].index.tolist()
    if bad:
        raise ValueError(f"rosters have no rookie year in {bad}; rewrite the parquet cache with load.cache()")


def load(name: str, data_dir: str | None = None) -> pd.DataFrame:
    data_dir = data_dir or os.environ.get("PROJECTIONS_DATA_DIR")
    if data_dir:
        df = pd.read_parquet(Path(data_dir) / f"{name}.parquet")
    else:
        df = _read_snowflake(name)
    if name == "schedules":
        df["home_team"] = df["home_team"].replace(TEAM_CODE_MAP)
        df["away_team"] = df["away_team"].replace(TEAM_CODE_MAP)
    if name == "rosters":
        _check_rookie_years(df)
    return df


def load_all(data_dir: str | None = None) -> dict[str, pd.DataFrame]:
    return {name: load(name, data_dir) for name in TABLES}


def cache(data_dir: str) -> None:
    """Snapshot the Snowflake inputs to parquet for fast local iteration."""
    out = Path(data_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name in TABLES:
        _read_snowflake(name).to_parquet(out / f"{name}.parquet", index=False)
