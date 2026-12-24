-- one row per player and season, from that season's roster: the position, team and
-- jersey number to show beside a player's stats. a player who changed teams has a roster
-- row per team; the latest week's row wins, so team and number are where the player finished.
-- 2014-2015 rosters use gsis codes (ARZ, BLT, CLV, HST, SL) and pre-move codes
-- (OAK, SD, STL); they are mapped to the codes the facts use
with rosters as (

    select
        gsis_id as player_id,
        season,
        case team
            when 'ARZ' then 'ARI'
            when 'BLT' then 'BAL'
            when 'CLV' then 'CLE'
            when 'HST' then 'HOU'
            when 'SL' then 'LA'
            when 'STL' then 'LA'
            when 'OAK' then 'LV'
            when 'SD' then 'LAC'
            else team
        end as team,
        position,
        jersey_number,
        week
    from {{ ref('stg_rosters') }}
    where gsis_id is not null

)

select
    player_id,
    season,
    team,
    position,
    jersey_number
from rosters
qualify row_number() over (
    partition by player_id, season
    order by week desc nulls last, team
) = 1
