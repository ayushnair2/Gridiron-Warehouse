-- kicks checked against official final scores: touchdowns, two-point tries and safeties are all
-- even, so what is left of a team's score after its kicks must be even and not negative
with kicks as (

    select game_id, team, sum(points) as points from {{ ref('fct_kicker_game') }} group by 1, 2

),

scores as (

    select game_id, home_team as team, home_score as score from {{ ref('dim_game') }} where is_played
    union all
    select game_id, away_team, away_score from {{ ref('dim_game') }} where is_played

)

select s.*, coalesce(k.points, 0) as kicked
from scores s
left join kicks k using (game_id, team)
where (s.score - coalesce(k.points, 0) < 0 or mod(s.score - coalesce(k.points, 0), 2) <> 0)
  -- games nflverse has no player stats for
  and s.game_id in (select game_id from {{ ref('stg_player_stats') }})
