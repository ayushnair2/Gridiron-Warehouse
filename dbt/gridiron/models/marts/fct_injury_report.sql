-- one row per player, team and week of the weekly injury report, 2009 on
select
    gsis_id as player_id,
    season,
    week,
    team,
    full_name as player_name,
    position,
    injury,
    status,
    practice_status
from {{ ref('stg_injuries') }}
