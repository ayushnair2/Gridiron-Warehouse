-- nflverse writes 0 for a stat it doesn't have. all of these are recorded since 1999, so a season
-- that adds up to nothing is a hole in the source and must become null in staging
select season, 'punting' as side
from {{ ref('fct_punter_season') }}
group by season
having least(sum(punts), sum(punts_blocked), sum(punt_yards), sum(inside_20), sum(touchbacks), sum(fair_catches),
             sum(downed), sum(out_of_bounds), sum(punts_returned), sum(return_yards_allowed)) <= 0
union all
select season, 'returns'
from {{ ref('fct_returner_season') }}
group by season
having least(sum(punt_returns), sum(punt_return_yards), sum(kickoff_returns), sum(kickoff_return_yards)) <= 0
