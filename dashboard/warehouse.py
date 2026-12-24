"""Snowflake access for every page. Results are cached per query and parameters."""

import os
import re
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import metrics

REPO_ROOT = Path(__file__).resolve().parents[1]

# ingest/ is a plain directory, not a package: put it on the path and reuse the
# key-pair connection from db.py rather than duplicating the auth here
sys.path.append(str(REPO_ROOT / "ingest"))
# db.py calls load_dotenv() with no path, which resolves against the working
# directory; load the repo .env explicitly so the app works from anywhere
load_dotenv(REPO_ROOT / ".env")

from db import connect  # noqa: E402

def _schema() -> str:
    """The schema dbt built into (DBT_SCHEMA), so a dev build can be previewed."""
    schema = os.environ.get("DBT_SCHEMA", "ANALYTICS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", schema):
        raise ValueError(f"DBT_SCHEMA must be an unquoted Snowflake identifier, got {schema!r}")
    return schema


SCHEMA = _schema()
A = f"NFL_ANALYTICS.{SCHEMA}"
# the warehouse changes once a week; six hours keeps a long-running app reasonably fresh
TTL = timedelta(hours=6)
# session or token expiry, and a connection that dropped: worth one reconnect.
# anything else (a missing table, no privileges) is a real error and surfaces as-is
RECONNECT_ERRNOS = {390111, 390112, 390114, 250001, 250002}


@st.cache_resource(show_spinner=False)
def _connection():
    """One key-pair connection per server process, shared by every session's queries."""
    return connect()


def _should_reconnect(conn, err: Exception) -> bool:
    return getattr(err, "errno", None) in RECONNECT_ERRNOS or conn.is_closed()


def _run(sql: str, params: tuple) -> pd.DataFrame:
    for attempt in (1, 2):
        conn = _connection()
        if conn.is_closed():
            _connection.clear()
            conn = _connection()
        cur = conn.cursor()
        try:
            return cur.execute(sql, params or None).fetch_pandas_all()
        except Exception as err:
            if attempt == 2 or not _should_reconnect(conn, err):
                raise
            _connection.clear()
        finally:
            cur.close()


@st.cache_data(ttl=TTL, show_spinner=False)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    return _run(sql, params)


def latest_snapshot(table: str) -> pd.DataFrame:
    """The newest published snapshot of a PREDICTIONS table, or empty if none exists.

    A table that was never written (fresh warehouse) raises "does not exist"; treat
    only that as no data, so a permissions or network failure still surfaces.
    """
    try:
        return query(f"""
            select * from NFL_ANALYTICS.PREDICTIONS.{table}
            qualify dense_rank() over (order by season desc, as_of_week desc, run_ts desc) = 1
        """)
    except Exception as e:
        if "does not exist" in str(e):
            return pd.DataFrame()
        raise


def snapshot_caption(df: pd.DataFrame) -> str:
    r = df.iloc[0]
    return (f"{int(r['SEASON'])} season as of week {int(r['AS_OF_WEEK'])} · "
            f"model {r['MODEL_VERSION']} · published {pd.Timestamp(r['RUN_TS']):%Y-%m-%d %H:%M} UTC")


SEASON_TOTALS = f"""
-- q:season_totals
-- regular-season totals per player and season; rates are derived from these sums
with games as (

    select
        player_id, season, week, team,
        coalesce(pass_attempts, 0) as dropbacks,
        coalesce(completions, 0) as completions,
        coalesce(passing_yards, 0) as passing_yards,
        coalesce(passing_tds, 0) as passing_tds,
        coalesce(interceptions, 0) as interceptions,
        coalesce(sacks, 0) as sacks,
        coalesce(carries, 0) as carries,
        coalesce(rushing_yards, 0) as rushing_yards,
        coalesce(rushing_tds, 0) as rushing_tds,
        coalesce(targets, 0) as targets,
        coalesce(receptions, 0) as receptions,
        coalesce(receiving_yards, 0) as receiving_yards,
        coalesce(receiving_tds, 0) as receiving_tds,
        coalesce(passing_epa, 0) as passing_epa,
        coalesce(rushing_epa, 0) as rushing_epa,
        coalesce(receiving_epa, 0) as receiving_epa
    from {A}.FCT_PLAYER_GAME
    where season_type = 'REG'

),

stints as (

    select player_id, season, team, count(*) as games, min(week) as first_week,
           max(week) as last_week
    from games
    group by 1, 2, 3

),

teams as (

    select
        player_id,
        season,
        listagg(team, '/') within group (order by first_week) as teams,
        -- main team (qualifiers, leaderboard): most games, a tie goes to the later team
        max_by(team, games * 100 + last_week) as team,
        -- where the player finished, for the header
        max_by(team, last_week) as last_team
    from stints
    group by 1, 2

),

team_games as (

    select season, team, count(*) as team_games
    from {A}.FCT_TEAM_GAME
    where season_type = 'REG'
    group by 1, 2

),

totals as (

    select
        player_id, season, count(*) as games,
        sum(dropbacks) as dropbacks, sum(completions) as completions,
        sum(passing_yards) as passing_yards, sum(passing_tds) as passing_tds,
        sum(interceptions) as interceptions, sum(sacks) as sacks,
        sum(carries) as carries, sum(rushing_yards) as rushing_yards,
        sum(rushing_tds) as rushing_tds, sum(targets) as targets,
        sum(receptions) as receptions, sum(receiving_yards) as receiving_yards,
        sum(receiving_tds) as receiving_tds, sum(passing_epa) as passing_epa,
        sum(rushing_epa) as rushing_epa, sum(receiving_epa) as receiving_epa
    from games
    group by 1, 2

)

select
    t.*,
    p.player_name,
    coalesce(ps.position, p.position) as position,
    tm.team,
    tm.teams,
    tm.last_team,
    tg.team_games,
    -- the roster number only describes the team the player finished with if the roster agrees
    iff(ps.team = tm.last_team, ps.jersey_number, null) as jersey_number
from totals t
join teams tm using (player_id, season)
join team_games tg on tg.season = t.season and tg.team = tm.team
join {A}.DIM_PLAYER p using (player_id)
left join {A}.DIM_PLAYER_SEASON ps using (player_id, season)
"""

GAME_LOG = f"""
-- q:game_log
select
    g.season, g.week, g.season_type, g.game_id, g.team, g.opponent,
    iff(t.home_team = g.team, 'vs', '@') as venue,
    coalesce(g.pass_attempts, 0) as dropbacks,
    coalesce(g.completions, 0) as completions,
    coalesce(g.passing_yards, 0) as passing_yards,
    coalesce(g.passing_tds, 0) as passing_tds,
    coalesce(g.interceptions, 0) as interceptions,
    coalesce(g.sacks, 0) as sacks,
    coalesce(g.carries, 0) as carries,
    coalesce(g.rushing_yards, 0) as rushing_yards,
    coalesce(g.rushing_tds, 0) as rushing_tds,
    coalesce(g.targets, 0) as targets,
    coalesce(g.receptions, 0) as receptions,
    coalesce(g.receiving_yards, 0) as receiving_yards,
    coalesce(g.receiving_tds, 0) as receiving_tds,
    coalesce(g.passing_epa, 0) + coalesce(g.rushing_epa, 0) + coalesce(g.receiving_epa, 0) as epa
from {A}.FCT_PLAYER_GAME g
left join {A}.FCT_TEAM_GAME t on t.team = g.team and t.game_id = g.game_id
where g.player_id = %s
order by g.season, g.week
"""


def _lower(df: pd.DataFrame) -> pd.DataFrame:
    return df.rename(columns=str.lower)


@st.cache_data(ttl=TTL, show_spinner=False)
def season_table() -> pd.DataFrame:
    return metrics.prepare(_lower(query(SEASON_TOTALS)))


@st.cache_data(ttl=TTL, show_spinner=False)
def teams() -> pd.DataFrame:
    return _lower(query(f"-- q:teams\nselect * from {A}.TEAMS")).set_index("team")


def game_log(player_id: str) -> pd.DataFrame:
    return _lower(query(GAME_LOG, (player_id,)))


TEAM_GAMES = f"""
-- q:team_games
-- offence per team and game; a team's defence is its opponent's row in the same game
select team, game_id, season, week, season_type, opponent, home_team,
       plays, total_epa, success_rate, pass_epa, rush_epa, pass_attempts, rush_attempts,
       total_yards, touchdowns, turnovers
from {A}.FCT_TEAM_GAME
"""

PLAYER_WEEKS = f"""
-- q:player_weeks
select player_id, week, team,
       coalesce(pass_attempts, 0) + coalesce(carries, 0) + coalesce(targets, 0) as plays,
       coalesce(passing_epa, 0) + coalesce(rushing_epa, 0) + coalesce(receiving_epa, 0) as epa
from {A}.FCT_PLAYER_GAME
where season = %s and season_type = 'REG'
"""

LAST_UPDATED = """
-- q:last_updated
select table_name, last_altered
from NFL_ANALYTICS.INFORMATION_SCHEMA.TABLES
where table_schema = %s and table_name in ('FCT_PLAYER_GAME', 'FCT_TEAM_GAME')
"""


@st.cache_data(ttl=TTL, show_spinner=False)
def team_games() -> pd.DataFrame:
    """Every team-game with its defensive side attached (the opponent's offence that game)."""
    g = _lower(query(TEAM_GAMES))
    opp = g[["game_id", "team", "plays", "total_epa", "success_rate"]].rename(columns={
        "team": "opponent", "plays": "def_plays", "total_epa": "def_epa",
        "success_rate": "def_success_rate"})
    return g.merge(opp, on=["game_id", "opponent"], how="left")


def player_weeks(season: int) -> pd.DataFrame:
    return _lower(query(PLAYER_WEEKS, (int(season),)))


def last_updated() -> pd.Timestamp | None:
    d = _lower(query(LAST_UPDATED, (SCHEMA,)))
    return None if d.empty else pd.Timestamp(d["last_altered"].max())
