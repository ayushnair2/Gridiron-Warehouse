-- league-wide, wins equal losses and points for equal points against, and the seed's divisions
-- must agree with the schedule's own division-game flag
select season::varchar as problem
from {{ ref('fct_team_season') }}
group by season
having sum(wins) <> sum(losses) or sum(points_for) <> sum(points_against)

union all

select s.game_id
from {{ ref('stg_schedules') }} s
join {{ ref('dim_game') }} g using (game_id)
join {{ ref('team_divisions') }} h on h.team = g.home_team and s.season between h.first_season and h.last_season
join {{ ref('team_divisions') }} a on a.team = g.away_team and s.season between a.first_season and a.last_season
where s.div_game = 1 and h.division <> a.division
   or s.div_game = 0 and h.division = a.division and s.game_type = 'REG'

union all

-- one champion per finished season
select season::varchar
from {{ ref('fct_team_season') }}
where is_complete
group by season
having count_if(playoff_result = 'Won Super Bowl') <> 1 or count_if(playoff_result = 'Lost Super Bowl') <> 1
