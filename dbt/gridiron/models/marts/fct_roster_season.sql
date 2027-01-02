-- one row per player and season on a roster, practice squads included: who was where, and how much
-- they played. this is the only mart with blockers and long snappers, who have no stats.
-- games and snaps are regular season and start in 2012. before that no source loaded here says
-- who played, so they are null, never 0; from 2012 a player with no snaps really played none
with snaps as (

    select
        s.gsis_id as player_id,
        s.season,
        s.week,
        s.team,
        s.offense_snaps,
        s.defense_snaps,
        s.special_teams_snaps
    from {{ ref('stg_snap_counts') }} s
    join {{ ref('dim_game') }} g using (game_id)
    where g.season_type = 'REG'

),

played as (

    select
        player_id,
        season,
        count(*) as games,
        sum(offense_snaps) as offense_snaps,
        sum(defense_snaps) as defense_snaps,
        sum(special_teams_snaps) as special_teams_snaps
    from snaps
    group by 1, 2

),

-- since 2016 rosters name only the last team of a season, so earlier ones come from the snaps
team_weeks as (

    select gsis_id as player_id, season, {{ current_team('team') }} as team, week
    from {{ ref('stg_rosters') }}
    where gsis_id is not null
    union all
    select player_id, season, team, week from snaps

),

stints as (

    select
        w.player_id,
        w.season,
        w.team,
        -- in the order they were left, ending with the team the season ended on
        row_number() over (
            partition by w.player_id, w.season
            order by iff(w.team = max(p.team), 1, 0), max(w.week) nulls first, w.team
        ) as place
    from team_weeks w
    join {{ ref('dim_player_season') }} p using (player_id, season)
    group by 1, 2, 3

),

teams as (

    select player_id, season, {{ list_in_order('team', 'place') }} as teams
    from stints
    group by 1, 2

),

positions as (

    select
        *,
        -- the depth chart says which lineman, or which specialist, where the position doesn't
        iff(position is null or position in ('OL', 'SPEC'), coalesce(depth_chart_position, position), position) as said
    from {{ ref('dim_player_season') }}

)

select
    p.player_id,
    p.season,
    t.teams,
    p.team as last_team,
    case p.said when 'OT' then 'T' when 'OG' then 'G' else p.said end as position,
    {{ roster_group('p.said') }} as position_group,
    p.jersey_number,
    p.status,
    iff(c.season is null, null, coalesce(s.games, 0)) as games,
    iff(c.season is null, null, coalesce(s.offense_snaps, 0)) as offense_snaps,
    iff(c.season is null, null, coalesce(s.defense_snaps, 0)) as defense_snaps,
    iff(c.season is null, null, coalesce(s.special_teams_snaps, 0)) as special_teams_snaps
from positions p
join teams t using (player_id, season)
left join played s using (player_id, season)
left join (select distinct season from snaps) c on c.season = p.season
