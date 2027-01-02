-- one row per player and season, from that season's roster: the position, team and
-- jersey number to show beside a player's stats. a player who changed teams has a roster
-- row per team; the latest week's row wins, so team and number are where the player finished.
-- 1999-2001 rosters have no week, but mark the team a player left with a status starting TR
-- rosters use the codes of their time; current_team() maps them to the facts' codes
with rosters as (

    select
        gsis_id as player_id,
        season,
        {{ current_team('team') }} as team,
        position,
        depth_chart_position,
        jersey_number,
        status,
        week
    from {{ ref('stg_rosters') }}
    where gsis_id is not null

)

select
    player_id,
    season,
    team,
    position,
    depth_chart_position,
    jersey_number,
    status
from rosters
qualify row_number() over (
    partition by player_id, season
    order by week desc nulls last, iff(status like 'TR%', 1, 0), team
) = 1
