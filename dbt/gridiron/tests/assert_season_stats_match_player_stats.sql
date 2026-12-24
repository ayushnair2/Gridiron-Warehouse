-- season totals built from play-by-play must equal nflverse's player stats for every
-- player, season and season type: passing yards and TDs, rushing yards and TDs, and
-- receiving TDs. receiving yards are left out on purpose: on plays with two or more
-- laterals, play-by-play names only the last lateral receiver, so the middle player's
-- yards can't be credited (46 player-games, 293 yards across 2014-2026), and two games
-- differ between the two nflverse sources themselves
with facts as (

    select
        player_id, season, season_type,
        sum(coalesce(passing_yards, 0)) as passing_yards,
        sum(coalesce(passing_tds, 0)) as passing_tds,
        sum(coalesce(rushing_yards, 0)) as rushing_yards,
        sum(coalesce(rushing_tds, 0)) as rushing_tds,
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
where coalesce(f.passing_yards, 0) <> coalesce(o.passing_yards, 0)
   or coalesce(f.passing_tds, 0) <> coalesce(o.passing_tds, 0)
   or coalesce(f.rushing_yards, 0) <> coalesce(o.rushing_yards, 0)
   or coalesce(f.rushing_tds, 0) <> coalesce(o.rushing_tds, 0)
   or coalesce(f.receiving_tds, 0) <> coalesce(o.receiving_tds, 0)
