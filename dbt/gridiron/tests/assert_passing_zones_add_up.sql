-- a player's zones (including 'unknown') must add up to the season's attempts and
-- completions, so no throw is dropped or counted twice; targets likewise for receivers
with zones as (

    select role, player_id, season, sum(attempts) as attempts, sum(completions) as completions
    from {{ ref('fct_passing_zone') }}
    where player_id <> 'LEAGUE'
    group by 1, 2, 3

)

select z.*
from zones z
left join {{ ref('fct_player_season') }} s using (player_id, season)
where z.attempts is distinct from iff(z.role = 'passer', s.dropbacks - s.sacks, s.targets)
   or z.completions is distinct from iff(z.role = 'passer', s.completions, s.receptions)
