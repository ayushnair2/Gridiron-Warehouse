-- air yards don't exist before 2006. a zero there would read as "thrown at the line of
-- scrimmage", so every pre-2006 value must be null
select player_id, game_id, 'air yards before 2006' as problem
from {{ ref('fct_player_game') }}
where season < 2006
  and (air_yards is not null or receiving_air_yards is not null or cpoe is not null)

union all

select player_id, season::varchar, 'receiver air yards before 2006'
from {{ ref('fct_receiver_season') }}
where season < 2006
  and (air_yards is not null or air_yards_share is not null or depth_of_target is not null)

union all

-- the 2003-2008 gap: with no receiver on incompletions, every catch rate would be 100%
select null, season::varchar, 'catch rate too high: targets lost on incompletions'
from {{ ref('fct_player_season') }}
group by season
having sum(receptions) / nullif(sum(targets), 0) > 0.75
