-- every split of a team's plays covers the same plays as its season: each quarter split
-- sums to fct_team_game's plays, defence mirrors the opponents' offence, and the league
-- row is the sum of the 32 teams
with splits as (

    select role, entity_id as team, season, sum(plays) as plays
    from {{ ref('fct_split') }}
    where entity = 'team' and split = 'quarter' and entity_id <> 'LEAGUE'
    group by 1, 2, 3

),

games as (

    select 'offence' as role, team, season, sum(plays) as plays
    from {{ ref('fct_team_game') }}
    where season_type = 'REG'
    group by 1, 2, 3
    union all
    select 'defence', opponent, season, sum(plays)
    from {{ ref('fct_team_game') }}
    where season_type = 'REG'
    group by 1, 2, 3

)

select role, team, season, s.plays, g.plays as expected
from splits s
full outer join games g using (role, team, season)
where s.plays is distinct from g.plays

union all

select role, 'LEAGUE', season,
       sum(iff(entity_id = 'LEAGUE', plays, 0)), sum(iff(entity_id <> 'LEAGUE', plays, 0))
from {{ ref('fct_split') }}
where entity = 'team'
group by role, season
having sum(iff(entity_id = 'LEAGUE', plays, 0)) <> sum(iff(entity_id <> 'LEAGUE', plays, 0))
