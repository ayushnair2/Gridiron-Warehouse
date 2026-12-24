"""Every dataset the dashboard reads, as one parameter-free query each.

The single copy of the dashboard's SQL. In snowflake mode the app runs these; the
pipeline's export task runs the same text and writes each result to parquet, which
snapshot mode reads back. Per-player and per-season slices are taken in pandas after
loading, the same way in both modes, so neither mode has a query of its own.

Pure strings: importing this module touches no database and needs no secrets.
"""

import os
import re


def schema() -> str:
    """The schema dbt built into (DBT_SCHEMA), so a dev build can be previewed."""
    s = os.environ.get("DBT_SCHEMA", "ANALYTICS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", s):
        raise ValueError(f"DBT_SCHEMA must be an unquoted Snowflake identifier, got {s!r}")
    return s


SCHEMA = schema()
A = f"NFL_ANALYTICS.{SCHEMA}"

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

# one row per player and game, every season type: game logs and weekly risers both
# slice this, so a player page needs no query of its own
PLAYER_GAMES = f"""
-- q:player_games
select
    g.player_id, g.season, g.week, g.season_type, g.game_id, g.team, g.opponent,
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
"""

TEAMS = f"""
-- q:teams
select * from {A}.TEAMS
"""

TEAM_GAMES = f"""
-- q:team_games
-- offence per team and game; a team's defence is its opponent's row in the same game
select team, game_id, season, week, season_type, opponent, home_team,
       plays, total_epa, success_rate, pass_epa, rush_epa, pass_attempts, rush_attempts,
       total_yards, touchdowns, turnovers
from {A}.FCT_TEAM_GAME
"""

# cpoe is stored as a per-game mean, so it is reweighted by that game's attempts.
# this is an approximation: cpoe is undefined on ~9% of dropbacks (sacks,
# throwaways), so attempts is not exactly its denominator. measured against
# play-level truth the error averages 0.12 cpoe points; a plain AVG is off by up to 8.
# nflverse pass_attempt is a pass-PLAY flag, so pass_attempts already counts sacks:
# it is dropbacks, and epa/dropback needs no adjustment. official attempts, which
# completion pct is measured against, are dropbacks minus sacks.
# NFL passer qualifier: 14 official attempts per team game, measured against the
# team a QB threw the most for, so a mid-season trade doesn't double the bar.
# grouped by player_id, not name: abbreviated names collide (two J.Daniels in 2026)
QB_SEASONS = f"""
-- q:qb_seasons
with team_games as (
    select season, team, count(*) as team_games
    from {A}.FCT_TEAM_GAME
    where season_type = 'REG'
    group by season, team
),
primary_team as (
    select season, player_id, team
    from {A}.FCT_PLAYER_GAME
    where season_type = 'REG'
    group by season, player_id, team
    qualify row_number() over (
        partition by season, player_id
        order by sum(pass_attempts) - sum(sacks) desc, team
    ) = 1
),
passers as (
    select
        season,
        player_id,
        max(player_name) as player_name,
        sum(passing_epa) / sum(pass_attempts) as epa_per_dropback,
        sum(cpoe * pass_attempts) / sum(pass_attempts) as cpoe,
        sum(completions) / (sum(pass_attempts) - sum(sacks)) * 100 as completion_pct,
        sum(pass_attempts) - sum(sacks) as attempts,
        sum(pass_attempts) as dropbacks,
        count(*) as games
    from {A}.FCT_PLAYER_GAME
    where season_type = 'REG'
    group by season, player_id
    having sum(pass_attempts) > 0
)
select
    season, player_id, p.player_name, t.team, p.epa_per_dropback, p.cpoe, p.completion_pct,
    p.attempts, p.dropbacks, p.games, g.team_games
from passers p
join primary_team t using (season, player_id)
join team_games g using (season, team)
where p.attempts >= 14 * g.team_games
order by season, p.epa_per_dropback desc
"""

# split at week 9 rather than at a fixed game count: regular seasons ran 17 weeks
# before 2021 and 18 after, so <=9 / >9 halves both eras sensibly
TEAM_SPLITS = f"""
-- q:team_splits
select
    team,
    season,
    sum(case when week <= 9 then total_epa end)
        / nullif(sum(case when week <= 9 then plays end), 0) as early_epa,
    sum(case when week >  9 then total_epa end)
        / nullif(sum(case when week >  9 then plays end), 0) as late_epa,
    count_if(week <= 9) as early_games,
    count_if(week >  9) as late_games
from {A}.FCT_TEAM_GAME
where season_type = 'REG'
group by team, season
"""

# SCHEMA is validated above, so it is safe as a literal here
LAST_UPDATED = f"""
-- q:last_updated
select table_name, last_altered
from NFL_ANALYTICS.INFORMATION_SCHEMA.TABLES
where table_schema = '{SCHEMA}' and table_name in ('FCT_PLAYER_GAME', 'FCT_TEAM_GAME')
"""

PREDICTION_TABLES = ["PLAYER_PROJECTIONS", "AWARD_PROBABILITIES", "PROJECTION_BACKTEST",
                     "PROJECTION_BACKTEST_TOTALS", "AWARD_BACKTEST", "AWARD_IN_PROGRESS_BACKTEST"]


def latest_snapshot_sql(table: str) -> str:
    """The newest published snapshot of a PREDICTIONS table."""
    if table not in PREDICTION_TABLES:
        raise ValueError(f"unknown predictions table {table!r}")
    return f"""
-- q:predictions
select * from NFL_ANALYTICS.PREDICTIONS.{table}
qualify dense_rank() over (order by season desc, as_of_week desc, run_ts desc) = 1
"""


DATASETS = {
    "season_totals": SEASON_TOTALS,
    "player_games": PLAYER_GAMES,
    "teams": TEAMS,
    "team_games": TEAM_GAMES,
    "qb_seasons": QB_SEASONS,
    "team_splits": TEAM_SPLITS,
    "last_updated": LAST_UPDATED,
    **{t: latest_snapshot_sql(t) for t in PREDICTION_TABLES},
}
