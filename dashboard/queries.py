"""Every dataset the dashboard reads, as one query each.

The single copy of the dashboard's SQL. In warehouse mode the app runs these; the
pipeline's export task runs the same text and writes each result to parquet, which
snapshot mode reads back. DATASETS are loaded whole. SEASON_DATASETS are large, so both
modes load them one season at a time, and only when a page needs that season.
Calculations belong in the dbt marts; these queries only select from them.

Pure strings: importing this module touches no database and needs no secrets.
"""

import os
import re


def schema() -> str:
    """The schema dbt built into (DBT_SCHEMA), so a dev build can be previewed."""
    s = os.environ.get("DBT_SCHEMA", "ANALYTICS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", s):
        raise ValueError(f"DBT_SCHEMA must be an unquoted identifier, got {s!r}")
    return s


def predictions_schema() -> str:
    s = os.environ.get("PREDICTIONS_SCHEMA", "PREDICTIONS")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", s):
        raise ValueError(f"PREDICTIONS_SCHEMA must be an unquoted identifier, got {s!r}")
    return s


SCHEMA = schema()
A = f"NFL_ANALYTICS.{SCHEMA}"
P = f"NFL_ANALYTICS.{predictions_schema()}"

SEASON_TOTALS = f"""
-- q:season_totals
-- regular-season totals per player and season; rates are derived from these sums
select * from {A}.FCT_PLAYER_SEASON
order by season, player_id
"""

# one row per player and game, every season type: game logs, weekly risers and box scores
PLAYER_GAMES = f"""
-- q:player_games
select
    g.player_id, p.player_name, p.position, g.season, g.week, g.season_type, g.game_id, g.team, g.opponent,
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
    round(coalesce(g.passing_epa, 0) + coalesce(g.rushing_epa, 0) + coalesce(g.receiving_epa, 0), 6) as epa
from {A}.FCT_PLAYER_GAME g
join {A}.DIM_PLAYER p using (player_id)
left join {A}.FCT_TEAM_GAME t on t.team = g.team and t.game_id = g.game_id
"""

TEAMS = f"""
-- q:teams
select * from {A}.TEAMS
order by team
"""

TEAM_NAMES = f"""
-- q:team_names
select * from {A}.TEAM_NAMES
order by team, first_season
"""

TEAM_GAMES = f"""
-- q:team_games
-- offence per team and game; a team's defence is its opponent's row in the same game
select team, game_id, season, week, season_type, opponent, home_team,
       plays, total_epa, success_rate, pass_epa, rush_epa, pass_attempts, rush_attempts,
       total_yards, touchdowns, turnovers, completions, passing_yards, rushing_yards, first_downs
from {A}.FCT_TEAM_GAME
order by season, week, game_id, team
"""

# played games only, and whether play-by-play exists (three 1999-2000 games have none)
GAMES = f"""
-- q:games
select g.game_id, g.season, g.week, g.season_type, g.game_type, g.gameday, g.home_team, g.away_team,
       g.home_score, g.away_score, g.overtime,
       exists (select 1 from {A}.FCT_TEAM_GAME t where t.game_id = g.game_id) as has_plays
from {A}.DIM_GAME g
where g.is_played
order by g.season, g.gameday, g.game_id
"""

GAME_PLAYS = f"""
-- q:game_plays
select season, game_id, play_number, qtr, quarter_seconds_remaining, elapsed_seconds, posteam,
       round(home_wp, 4) as home_wp, round(home_wp_after, 4) as home_wp_after, round(swing, 4) as swing,
       home_score_before, away_score_before, home_score, away_score, swing_rank, description
from {A}.FCT_GAME_PLAY
"""

PASSING_ZONES = f"""
-- q:passing_zones
select season, role, player_id, depth, direction, attempts, completions, yards, touchdowns,
       interceptions, round(epa, 6) as epa
from {A}.FCT_PASSING_ZONE
"""

SPLITS = f"""
-- q:splits
select season, entity, role, entity_id, split, value, plays, round(epa, 6) as epa, successes, yards, touchdowns,
       first_downs, pass_attempts, completions, interceptions, sacks
from {A}.FCT_SPLIT
"""

RECEIVER_USAGE = f"""
-- q:receiver_usage
select player_id, season, games_with_target, targets, receptions, receiving_yards, air_yards,
       team_targets, team_air_yards, target_share::double as target_share, air_yards_share, depth_of_target
from {A}.FCT_RECEIVER_SEASON
order by season, player_id
"""

SIMILAR_SEASONS = f"""
-- q:similar_seasons
select player_id, season, similarity_rank, similar_player_id, similar_season, round(distance, 6) as distance
from {A}.FCT_SIMILAR_SEASON
order by player_id, season, similarity_rank
"""

# every season in one file, for the Stat Finder and Records: a question about "since 2010"
# can't be answered one season at a time. position is that season's, as on the leaderboards
ALL_PLAYER_GAMES = f"""
-- q:all_player_games
select g.* exclude (position), coalesce(ps.position, g.position) as position
from ({PLAYER_GAMES}) g
left join {A}.DIM_PLAYER_SEASON ps using (player_id, season)
order by g.season, g.game_id, g.player_id
"""

DEFENDER_GAMES = f"""
-- q:defender_games
select g.* exclude (snap_share), round(g.snap_share, 2) as snap_share, p.player_name,
       coalesce(ps.position, p.position) as position,
       iff(t.home_team = g.team, 'vs', '@') as venue
from {A}.FCT_DEFENDER_GAME g
join {A}.DIM_PLAYER p using (player_id)
left join {A}.DIM_PLAYER_SEASON ps using (player_id, season)
left join {A}.DIM_GAME t on t.game_id = g.game_id
order by g.season, g.game_id, g.player_id
"""

KICKER_GAMES = f"""
-- q:kicker_games
select g.*, p.player_name, iff(t.home_team = g.team, 'vs', '@') as venue
from {A}.FCT_KICKER_GAME g
join {A}.DIM_PLAYER p using (player_id)
left join {A}.DIM_GAME t on t.game_id = g.game_id
order by g.season, g.game_id, g.player_id
"""

PUNTER_GAMES = f"""
-- q:punter_games
select g.*, p.player_name, iff(t.home_team = g.team, 'vs', '@') as venue
from {A}.FCT_PUNTER_GAME g
join {A}.DIM_PLAYER p using (player_id)
left join {A}.DIM_GAME t on t.game_id = g.game_id
order by g.season, g.game_id, g.player_id
"""

RETURNER_GAMES = f"""
-- q:returner_games
select g.*, p.player_name, coalesce(ps.position, p.position) as position,
       iff(t.home_team = g.team, 'vs', '@') as venue
from {A}.FCT_RETURNER_GAME g
join {A}.DIM_PLAYER p using (player_id)
left join {A}.DIM_PLAYER_SEASON ps using (player_id, season)
left join {A}.DIM_GAME t on t.game_id = g.game_id
order by g.season, g.game_id, g.player_id
"""

DEFENDER_SEASONS = f"""
-- q:defender_seasons
select * from {A}.FCT_DEFENDER_SEASON
order by season, player_id
"""

KICKER_SEASONS = f"""
-- q:kicker_seasons
select * from {A}.FCT_KICKER_SEASON
order by season, player_id
"""

PUNTER_SEASONS = f"""
-- q:punter_seasons
select * from {A}.FCT_PUNTER_SEASON
order by season, player_id
"""

RETURNER_SEASONS = f"""
-- q:returner_seasons
select * from {A}.FCT_RETURNER_SEASON
order by season, player_id
"""

TEAM_SEASONS = f"""
-- q:team_seasons
select * from {A}.FCT_TEAM_SEASON
order by season, team
"""

AWARD_WINNERS = f"""
-- q:award_winners
select season, award, player_id, player_name, position, team
from {A}.AWARD_WINNERS
order by season, award, player_name
"""

DRAFT_PICKS = f"""
-- q:draft_picks
select * from {A}.FCT_DRAFT_PICK
order by season, pick
"""

# everyone ever on a roster since 1999, blockers and long snappers included
ROSTER_PLAYERS = f"""
-- q:roster_players
select * from {A}.DIM_ROSTER_PLAYER
order by player_id
"""

ROSTER_SEASONS = f"""
-- q:roster_seasons
select * from {A}.FCT_ROSTER_SEASON
order by season, player_id
"""

UPCOMING_GAMES = f"""
-- q:upcoming_games
select g.game_id, g.season, g.week, g.game_type, g.gameday, s.gametime, g.home_team, g.away_team,
       s.location = 'Neutral' as neutral, s.stadium, s.roof, s.home_rest, s.away_rest
from {A}.DIM_GAME g
join {A}.STG_SCHEDULES s using (game_id)
where not g.is_played and g.season = (select max(season) from {A}.DIM_GAME where is_played)
order by g.gameday, s.gametime, g.game_id
"""

# the newest report only: that is the one for the games still to come
INJURIES = f"""
-- q:injuries
select season, week, team, player_id, player_name, position, injury, status, practice_status
from {A}.FCT_INJURY_REPORT
qualify dense_rank() over (order by season desc, week desc) = 1
order by team, player_name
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
        order by sum(pass_attempts) - sum(sacks) desc nulls last, team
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
order by season, p.epa_per_dropback desc, player_id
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
order by season, team
"""

# SCHEMA is validated above, so it is safe as a literal here. DuckDB keeps no time of change, so
# dbt records when it built (macros/duckdb.sql)
LAST_UPDATED = f"""
-- q:last_updated
select upper(table_name) as table_name, built_at as last_altered
from information_schema.tables cross join {A}.LAST_BUILD
where table_schema = '{SCHEMA}' and table_name in ('fct_player_game', 'fct_team_game')
order by table_name
""" if os.environ.get("WAREHOUSE", "duckdb").strip().lower() == "duckdb" else f"""
-- q:last_updated
select table_name, last_altered
from NFL_ANALYTICS.INFORMATION_SCHEMA.TABLES
where table_schema = '{SCHEMA}' and table_name in ('FCT_PLAYER_GAME', 'FCT_TEAM_GAME')
order by table_name
"""

PREDICTION_TABLES = ["PLAYER_PROJECTIONS", "AWARD_PROBABILITIES", "PROJECTION_BACKTEST",
                     "PROJECTION_BACKTEST_TOTALS", "AWARD_BACKTEST", "AWARD_IN_PROGRESS_BACKTEST",
                     "GAME_PREDICTIONS", "GAME_BACKTEST", "GAME_CALIBRATION"]


def latest_snapshot_sql(table: str) -> str:
    """The newest published snapshot of a PREDICTIONS table."""
    if table not in PREDICTION_TABLES:
        raise ValueError(f"unknown predictions table {table!r}")
    return f"""
-- q:predictions
select * from {P}.{table}
qualify dense_rank() over (order by season desc, as_of_week desc, run_ts desc) = 1
"""


def history_sql(table: str) -> str:
    """Every published snapshot of a PREDICTIONS table, in an order that keeps the file's hash stable."""
    return f"""
-- q:history
select * from {P}.{table}
order by all
"""


DATASETS = {
    "season_totals": SEASON_TOTALS,
    "teams": TEAMS,
    "team_names": TEAM_NAMES,
    "team_games": TEAM_GAMES,
    "games": GAMES,
    "qb_seasons": QB_SEASONS,
    "team_splits": TEAM_SPLITS,
    "last_updated": LAST_UPDATED,
    "receiver_usage": RECEIVER_USAGE,
    "similar_seasons": SIMILAR_SEASONS,
    "all_player_games": ALL_PLAYER_GAMES,
    "defender_games": DEFENDER_GAMES,
    "kicker_games": KICKER_GAMES,
    "punter_games": PUNTER_GAMES,
    "returner_games": RETURNER_GAMES,
    "defender_seasons": DEFENDER_SEASONS,
    "kicker_seasons": KICKER_SEASONS,
    "punter_seasons": PUNTER_SEASONS,
    "returner_seasons": RETURNER_SEASONS,
    "team_seasons": TEAM_SEASONS,
    "award_winners": AWARD_WINNERS,
    "draft_picks": DRAFT_PICKS,
    "roster_players": ROSTER_PLAYERS,
    "roster_seasons": ROSTER_SEASONS,
    "upcoming_games": UPCOMING_GAMES,
    "injuries": INJURIES,
    **{t: latest_snapshot_sql(t) for t in PREDICTION_TABLES},
}
# whole tables only some pages read: downloaded on first use, not at startup
LAZY = {"receiver_usage", "similar_seasons", "all_player_games", "defender_games", "kicker_games",
        "punter_games", "returner_games", "defender_seasons", "kicker_seasons", "punter_seasons",
        "returner_seasons", "team_seasons", "award_winners", "draft_picks",
        "roster_players", "roster_seasons", "injuries"}

# name -> (query, sort key). the sort, and rounding sums whose last bits vary between
# builds, make an unchanged season export to the same bytes, so its file keeps its name and
# isn't uploaded again
SEASON_DATASETS = {
    "player_games": (PLAYER_GAMES, "game_id, player_id"),
    "game_plays": (GAME_PLAYS, "game_id, play_number"),
    "passing_zones": (PASSING_ZONES, "role, player_id, depth, direction"),
    "splits": (SPLITS, "entity, role, entity_id, split, value"),
}


def season_sql(name: str, season: int) -> str:
    sql, order = SEASON_DATASETS[name]
    return f"select * from ({sql}) where season = {int(season)} order by {order}"
