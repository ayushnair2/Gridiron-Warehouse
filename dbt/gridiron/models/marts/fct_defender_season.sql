-- regular-season defensive totals per player and season, null where the season isn't covered.
-- is_qualified is the pool for ranks and percentiles: a defensive position, and a stat recorded
-- in at least 60% of the team's games. snaps would be the better test but start in 2012, and
-- one rule for every season keeps 2001 comparable with 2025
with games as (

    select * from {{ ref('fct_defender_game') }} where season_type = 'REG'

),

stints as (

    select player_id, season, team, count(*) as games, min(week) as first_week, max(week) as last_week
    from games
    group by 1, 2, 3

),

teams as (

    select
        player_id,
        season,
        {{ list_in_order('team', 'first_week') }} as teams,
        -- the rule fct_player_season uses: most games, a tie goes to the later team
        max_by(team, games * 100 + last_week) as team,
        max_by(team, last_week) as last_team
    from stints
    group by 1, 2

),

team_games as (

    select season, team, count(*) as team_games
    from {{ ref('fct_team_game') }}
    where season_type = 'REG'
    group by 1, 2

),

totals as (

    select
        player_id, season,
        -- before 2012 a game without a recorded stat can't be seen, so games can be a little low
        count(*) as games,
        count_if(has_stat) as stat_games,
        sum(snaps) as snaps,
        sum(tackles) as tackles,
        sum(solo_tackles) as solo_tackles,
        sum(assisted_tackles) as assisted_tackles,
        sum(tackles_for_loss) as tackles_for_loss,
        sum(sacks) as sacks,
        sum(qb_hits) as qb_hits,
        sum(interceptions) as interceptions,
        sum(interception_yards) as interception_yards,
        sum(passes_defended) as passes_defended,
        sum(forced_fumbles) as forced_fumbles,
        sum(fumble_recoveries) as fumble_recoveries,
        sum(defensive_tds) as defensive_tds,
        sum(safeties) as safeties,
        sum(targets) as targets,
        sum(completions_allowed) as completions_allowed,
        sum(yards_allowed) as yards_allowed,
        sum(tds_allowed) as tds_allowed,
        sum(pressures) as pressures,
        sum(missed_tackles) as missed_tackles,
        -- rounded: the last digits of an average depend on the order it was added up in, which
        -- could print a share of exactly 91.5% as 91 one week and 92 the next
        round(avg(snap_share), 6) as snap_share
    from games
    group by 1, 2

)

select
    t.*,
    p.player_name,
    coalesce(ps.position, p.position) as position,
    {{ defence_group('coalesce(ps.position, p.position)') }} as position_group,
    tm.team,
    tm.teams,
    tm.last_team,
    tg.team_games,
    iff(ps.team = tm.last_team, ps.jersey_number, null) as jersey_number,
    position_group is not null and t.stat_games >= 0.6 * tg.team_games as is_qualified
from totals t
join teams tm using (player_id, season)
join team_games tg on tg.season = t.season and tg.team = tm.team
join {{ ref('dim_player') }} p using (player_id)
left join {{ ref('dim_player_season') }} ps using (player_id, season)
