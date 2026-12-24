-- one row per game from the schedule, played or not. team codes are current ones, so a
-- game joins to the facts; game_id keeps the codes of its season (1999_01_OAK_GB)
select
    game_id,
    season,
    week,
    iff(game_type = 'REG', 'REG', 'POST') as season_type,
    game_type,
    gameday,
    {{ current_team('home_team') }} as home_team,
    {{ current_team('away_team') }} as away_team,
    home_score,
    away_score,
    coalesce(overtime, 0) = 1 as overtime,
    home_score is not null as is_played
from {{ ref('stg_schedules') }}
