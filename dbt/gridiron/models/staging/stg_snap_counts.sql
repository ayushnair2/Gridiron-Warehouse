-- 2012 on. one row per player and game they were on the field for, special teams included
select
    gsis_id,
    game_id,
    season,
    week,
    {{ current_team('team') }} as team,
    {{ current_team('opponent') }} as opponent,
    defense_snaps,
    defense_pct
from {{ source('nflverse', 'snap_counts') }}
