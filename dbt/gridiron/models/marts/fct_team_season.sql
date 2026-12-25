-- one row per team and season from the schedule: the regular-season record and how far the
-- team went in the playoffs. a cancelled game (Bills-Bengals 2022) was never played and counts
-- for neither side
with sides as (

    select season, week, season_type, game_type, home_team as team, away_team as opponent,
           home_score as scored, away_score as allowed, 'home' as venue
    from {{ ref('dim_game') }} where is_played
    union all
    select season, week, season_type, game_type, away_team, home_team, away_score, home_score, 'away'
    from {{ ref('dim_game') }} where is_played

),

games as (

    select
        s.*,
        case when scored > allowed then 1 when scored = allowed then 0.5 else 0 end as win_value,
        t.conference, t.division,
        t.division = o.division as is_division,
        t.conference = o.conference as is_conference
    from sides s
    join {{ ref('team_divisions') }} t
        on t.team = s.team and s.season between t.first_season and t.last_season
    join {{ ref('team_divisions') }} o
        on o.team = s.opponent and s.season between o.first_season and o.last_season

),

seasons as (

    select season, boolor_agg(game_type = 'SB' and is_played) as is_complete
    from {{ ref('dim_game') }}
    group by 1

),

playoffs as (

    select
        season, team,
        max_by(game_type, week) as last_round,
        max_by(win_value, week) = 1 as won_last
    from games
    where season_type = 'POST'
    group by 1, 2

)

select
    g.season,
    g.team,
    max(g.conference) as conference,
    max(g.division) as division,
    count(*) as games,
    count_if(win_value = 1) as wins,
    count_if(win_value = 0) as losses,
    count_if(win_value = 0.5) as ties,
    avg(win_value) as win_pct,
    sum(scored) as points_for,
    sum(allowed) as points_against,
    count_if(win_value = 1 and venue = 'home') as home_wins,
    count_if(win_value = 0 and venue = 'home') as home_losses,
    count_if(win_value = 0.5 and venue = 'home') as home_ties,
    count_if(win_value = 1 and is_division) as division_wins,
    count_if(win_value = 0 and is_division) as division_losses,
    count_if(win_value = 0.5 and is_division) as division_ties,
    count_if(win_value = 1 and is_conference) as conference_wins,
    count_if(win_value = 0 and is_conference) as conference_losses,
    count_if(win_value = 0.5 and is_conference) as conference_ties,
    max(s.is_complete) as is_complete,
    -- null while the season is running
    max(case
        when p.last_round = 'SB' and p.won_last then 'Won Super Bowl'
        when p.last_round = 'SB' then 'Lost Super Bowl'
        when p.last_round = 'CON' and not p.won_last then 'Lost conference championship'
        when p.last_round = 'DIV' and not p.won_last then 'Lost divisional round'
        when p.last_round = 'WC' and not p.won_last then 'Lost wild card round'
        when p.last_round is null and s.is_complete then 'Missed playoffs'
    end) as playoff_result
from games g
join seasons s using (season)
left join playoffs p using (season, team)
where g.season_type = 'REG'
group by 1, 2
