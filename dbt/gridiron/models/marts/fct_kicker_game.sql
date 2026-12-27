-- one row per player and game with a field goal or extra point attempt. an attempt counts
-- made, missed and blocked, so the distance bands add up to fg_att. longest is null in a game
-- without a make
select
    {{ real_player_id('player_id') }} as player_id,
    game_id,
    season,
    week,
    season_type,
    {{ current_team('team') }} as team,
    {{ current_team('opponent_team') }} as opponent,
    fg_made,
    fg_att,
    fg_blocked,
    fg_long,
    fg_made_0_19 + fg_made_20_29 + fg_made_30_39 as fg_made_under_40,
    fg_made_0_19 + fg_made_20_29 + fg_made_30_39
        + fg_missed_0_19 + fg_missed_20_29 + fg_missed_30_39 + {{ kicks_blocked(0, 39) }} as fg_att_under_40,
    fg_made_40_49,
    fg_made_40_49 + fg_missed_40_49 + {{ kicks_blocked(40, 49) }} as fg_att_40_49,
    fg_made_50_59 + fg_made_60_ as fg_made_50,
    fg_made_50_59 + fg_made_60_ + fg_missed_50_59 + fg_missed_60_ + {{ kicks_blocked(50, 99) }} as fg_att_50,
    pat_made,
    pat_att,
    gwfg_made as winning_fg_made,
    gwfg_att as winning_fg_att,
    3 * fg_made + pat_made as points
from {{ ref('stg_player_stats') }}
where (fg_att > 0 or pat_att > 0)
  and {{ real_player_id('player_id') }} is not null
