-- sourced from the facts so every team code used by a fact has a dim row.
-- nflverse gives a relocated franchise its current code in every season, so there are 32
-- no full team names: nothing ingested from nflverse carries them
select team
from (

    select team from {{ ref('fct_player_game') }}
    union
    select team from {{ ref('fct_team_game') }}

)
where team is not null
