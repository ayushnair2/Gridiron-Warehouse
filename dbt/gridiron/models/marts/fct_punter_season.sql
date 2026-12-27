-- regular-season punting totals per player and season. is_qualified: the NFL's own minimum for
-- the punting title, 2.5 punts per team game, about 30 punters a season
with games as (

    select * from {{ ref('fct_punter_game') }} where season_type = 'REG'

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
        listagg(team, '/') within group (order by first_week) as teams,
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
        player_id, season, count(*) as games,
        sum(punts) as punts,
        sum(punts_blocked) as punts_blocked,
        sum(punt_yards) as punt_yards,
        sum(net_yards) as net_yards,
        sum(inside_20) as inside_20,
        sum(touchbacks) as touchbacks,
        sum(fair_catches) as fair_catches,
        sum(downed) as downed,
        sum(out_of_bounds) as out_of_bounds,
        sum(punts_returned) as punts_returned,
        sum(return_yards_allowed) as return_yards_allowed,
        sum(return_tds_allowed) as return_tds_allowed,
        max(punt_long) as punt_long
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
    iff(ps.team = tm.last_team, ps.jersey_number, null) as jersey_number,
    t.punts >= 2.5 * tg.team_games as is_qualified
from totals t
join teams tm using (player_id, season)
join team_games tg on tg.season = t.season and tg.team = tm.team
join {{ ref('dim_player') }} p using (player_id)
left join {{ ref('dim_player_season') }} ps using (player_id, season)
