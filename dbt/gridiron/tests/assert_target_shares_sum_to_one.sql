-- a receiver's share must be over the team's targets in the same games. rebuilt here from
-- the player-game fact: if the denominator were wrong, shares wouldn't match
with team_games as (

    select game_id, team, sum(targets) as team_targets
    from {{ ref('fct_player_game') }}
    where season_type = 'REG'
    group by 1, 2

),

expected as (

    select f.player_id, f.season, sum(f.targets) as targets, sum(t.team_targets) as team_targets
    from {{ ref('fct_player_game') }} f
    join team_games t on t.game_id = f.game_id and t.team = f.team
    where f.season_type = 'REG' and f.targets > 0
    group by 1, 2

)

select *
from expected e
full outer join {{ ref('fct_receiver_season') }} r using (player_id, season)
where r.targets is distinct from e.targets
   or r.team_targets is distinct from e.team_targets
   or abs(r.target_share - e.targets / e.team_targets) > 0.000001
