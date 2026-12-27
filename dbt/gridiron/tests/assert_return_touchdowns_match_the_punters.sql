-- return touchdowns are counted from the plays, so they are checked against player stats: every
-- punt returned for a touchdown must also be charged to a punter, and no player has more return
-- touchdowns than special-teams ones
with scored as (

    select game_id, sum(punt_return_tds) as tds from {{ ref('fct_returner_game') }} group by 1

),

allowed as (

    select game_id, sum(return_tds_allowed) as tds from {{ ref('fct_punter_game') }} group by 1

)

select game_id, 'punt return touchdowns' as problem
from scored s full outer join allowed a using (game_id)
where coalesce(s.tds, 0) <> coalesce(a.tds, 0)
  -- nflverse has no returner id on Otis Amey's 75-yard touchdown
  and game_id <> '2005_01_STL_SF'

union all

select g.game_id, 'more return than special-teams touchdowns'
from {{ ref('fct_returner_game') }} g
join {{ ref('stg_player_stats') }} s using (player_id, game_id)
where g.punt_return_tds + g.kickoff_return_tds > s.special_teams_tds
