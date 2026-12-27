-- regular-season kicking totals per player and season. is_qualified: at least one field goal
-- attempt per team game, about 25-30 kickers a season
with games as (

    select * from {{ ref('fct_kicker_game') }} where season_type = 'REG'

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
        sum(fg_made) as fg_made,
        sum(fg_att) as fg_att,
        sum(fg_blocked) as fg_blocked,
        sum(fg_made_under_40) as fg_made_under_40,
        sum(fg_att_under_40) as fg_att_under_40,
        sum(fg_made_40_49) as fg_made_40_49,
        sum(fg_att_40_49) as fg_att_40_49,
        sum(fg_made_50) as fg_made_50,
        sum(fg_att_50) as fg_att_50,
        sum(pat_made) as pat_made,
        sum(pat_att) as pat_att,
        sum(winning_fg_made) as winning_fg_made,
        sum(winning_fg_att) as winning_fg_att,
        sum(points) as points,
        max(fg_long) as fg_long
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
    t.fg_att >= tg.team_games as is_qualified
from totals t
join teams tm using (player_id, season)
join team_games tg on tg.season = t.season and tg.team = tm.team
join {{ ref('dim_player') }} p using (player_id)
left join {{ ref('dim_player_season') }} ps using (player_id, season)
