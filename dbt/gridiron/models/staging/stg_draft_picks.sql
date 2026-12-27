-- every pick since 1980, with career totals to date from Pro Football Reference. career
-- columns are null for a player who never appeared in a game
select
    season,
    round,
    pick,
    {{ draft_franchise('team', 'season') }} as team,
    -- picks from before 1999 often carry an older id format
    {{ real_player_id('gsis_id') }} as player_id,
    pfr_player_id,
    pfr_player_name as player_name,
    position,
    college,
    hof as hall_of_fame,
    allpro as all_pros,
    probowls as pro_bowls,
    seasons_started,
    games,
    last_season,
    w_av as career_value
from {{ source('nflverse', 'draft_picks') }}
