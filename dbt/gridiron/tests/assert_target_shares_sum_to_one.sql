-- within one team-game, the targets of all its receivers are the team's targets; a season
-- share built on them can't exceed 1, and a team-season's targets add up to its receivers'
select r.season, sum(r.targets) as share_targets, any_value(f.targets) as fact_targets
from {{ ref('fct_receiver_season') }} r
join (
    select season, sum(targets) as targets
    from {{ ref('fct_player_game') }}
    where season_type = 'REG'
    group by 1
) f using (season)
group by 1
having sum(r.targets) <> any_value(f.targets)
