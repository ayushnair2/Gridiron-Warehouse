-- before 2012 nothing says who played, so a 0 there would be made up; from 2012 every roster
-- season has a count
select player_id, season, 'games before 2012' as problem
from {{ ref('fct_roster_season') }}
where season < 2012
  and coalesce(games, offense_snaps, defense_snaps, special_teams_snaps) is not null

union all

select player_id, season, 'no games since 2012'
from {{ ref('fct_roster_season') }}
where season between 2012 and (select max(season) from {{ ref('stg_snap_counts') }})
  and games is null

union all

-- and the counts agree with Pro Football Reference's career games. a few differ by a game or two
select null, null, 'games differ from the draft records for over 1% of players'
from (
    select d.player_id, max(d.career_games) as career, sum(s.games) as games
    from {{ ref('dim_roster_player') }} d
    join {{ ref('fct_roster_season') }} s using (player_id)
    where d.draft_year >= 2012 and d.career_games is not null
    group by 1
)
having avg(iff(abs(career - games) > 2, 1, 0)) > 0.01
