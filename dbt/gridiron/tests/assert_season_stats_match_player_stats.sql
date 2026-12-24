-- season totals built from play-by-play must equal nflverse's player stats for every
-- player, season and season type: passing yards and TDs, rushing yards and TDs,
-- receptions and receiving TDs. receiving yards are left out on purpose: on plays with two or more
-- laterals, play-by-play names only the last lateral receiver, so the middle player's
-- yards can't be credited, and a few games differ between the two nflverse sources
-- themselves (docs/coverage.md has the counts by season)
with facts as (

    select
        player_id, season, season_type,
        sum(coalesce(passing_yards, 0)) as passing_yards,
        sum(coalesce(passing_tds, 0)) as passing_tds,
        sum(coalesce(rushing_yards, 0)) as rushing_yards,
        sum(coalesce(rushing_tds, 0)) as rushing_tds,
        sum(coalesce(receptions, 0)) as receptions,
        sum(coalesce(receiving_tds, 0)) as receiving_tds
    from {{ ref('fct_player_game') }}
    group by 1, 2, 3

),

official as (

    select
        player_id, season, season_type,
        sum(coalesce(passing_yards, 0)) as passing_yards,
        sum(coalesce(passing_tds, 0)) as passing_tds,
        sum(coalesce(rushing_yards, 0)) as rushing_yards,
        sum(coalesce(rushing_tds, 0)) as rushing_tds,
        sum(coalesce(receptions, 0)) as receptions,
        sum(coalesce(receiving_tds, 0)) as receiving_tds
    from {{ ref('stg_player_stats') }}
    where player_id is not null
    group by 1, 2, 3

)

select *
from facts f
full outer join official o
    on f.player_id = o.player_id
    and f.season = o.season
    and f.season_type = o.season_type
where (coalesce(f.passing_yards, 0) <> coalesce(o.passing_yards, 0)
   or coalesce(f.passing_tds, 0) <> coalesce(o.passing_tds, 0)
   or coalesce(f.rushing_yards, 0) <> coalesce(o.rushing_yards, 0)
   or coalesce(f.rushing_tds, 0) <> coalesce(o.rushing_tds, 0)
   or coalesce(f.receptions, 0) <> coalesce(o.receptions, 0)
   or coalesce(f.receiving_tds, 0) <> coalesce(o.receiving_tds, 0))
  -- one play the sources credit differently: in 2004_14_NO_DAL a receiver threw a second,
  -- illegal pass, and play-by-play names him as the passer of the quarterback's 14 yards
  and not (
      coalesce(f.season, o.season) = 2004
      and coalesce(f.season_type, o.season_type) = 'REG'
      and coalesce(f.player_id, o.player_id) in ('00-0008561', '00-0016193')
      and abs(coalesce(f.passing_yards, 0) - coalesce(o.passing_yards, 0)) = 14
  )
