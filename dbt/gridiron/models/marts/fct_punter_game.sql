-- one row per player and game with a punt, blocked ones included. punts leaves blocked kicks
-- out, as the official punting average does; the official net average counts them, so a season's
-- net is net_yards / (punts + punts_blocked). net_yards = punt_yards less return yards and 20
-- a touchback. punt_long is null in a game where every punt was blocked
select
    {{ real_player_id('player_id') }} as player_id,
    game_id,
    season,
    week,
    season_type,
    {{ current_team('team') }} as team,
    {{ current_team('opponent_team') }} as opponent,
    pt_att as punts,
    pt_blocked as punts_blocked,
    pt_yards as punt_yards,
    pt_net_yards as net_yards,
    pt_long as punt_long,
    pt_inside_20 as inside_20,
    pt_touchback as touchbacks,
    pt_fair_caught as fair_catches,
    pt_downed as downed,
    pt_out_of_bounds as out_of_bounds,
    pt_returned as punts_returned,
    pt_return_yards as return_yards_allowed,
    pt_return_tds as return_tds_allowed
from {{ ref('stg_player_stats') }}
where (pt_att > 0 or pt_blocked > 0)
  and {{ real_player_id('player_id') }} is not null
