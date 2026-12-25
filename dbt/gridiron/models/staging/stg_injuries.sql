-- 2009 on. one row per player, team and week of a team's injury report. status is null
-- for a player who practised fully or was listed without a game status
select
    gsis_id,
    season,
    week,
    {{ current_team('team') }} as team,
    full_name,
    position,
    coalesce(report_primary_injury, practice_primary_injury) as injury,
    report_status as status,
    nullif(trim(practice_status, ' \n'), '') as practice_status
from {{ source('nflverse', 'injuries') }}
where {{ real_player_id('gsis_id') }} is not null
qualify row_number() over (
    partition by gsis_id, season, week, {{ current_team('team') }}
    order by date_modified desc nulls last, report_status nulls last
) = 1
