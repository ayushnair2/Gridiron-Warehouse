-- regular-season return totals per player and season. punts and kickoffs have a qualifier each:
-- 0.75 returns per team game. the NFL's own 1.25 would leave two kickoff returners in 2023 and
-- 2024, when most kickoffs were touchbacks
with games as (

    select * from {{ ref('fct_returner_game') }} where season_type = 'REG'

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
        -- a lateral is a game with return yards and no return
        count_if(punt_returns > 0 or punt_return_yards <> 0) as punt_return_games,
        count_if(kickoff_returns > 0 or kickoff_return_yards <> 0) as kickoff_return_games,
        sum(punt_returns) as punt_returns,
        sum(punt_return_yards) as punt_return_yards,
        sum(punt_return_tds) as punt_return_tds,
        sum(kickoff_returns) as kickoff_returns,
        sum(kickoff_return_yards) as kickoff_return_yards,
        sum(kickoff_return_tds) as kickoff_return_tds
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
    t.punt_returns >= 0.75 * tg.team_games as is_qualified_punts,
    t.kickoff_returns >= 0.75 * tg.team_games as is_qualified_kickoffs
from totals t
join teams tm using (player_id, season)
join team_games tg on tg.season = t.season and tg.team = tm.team
join {{ ref('dim_player') }} p using (player_id)
left join {{ ref('dim_player_season') }} ps using (player_id, season)
