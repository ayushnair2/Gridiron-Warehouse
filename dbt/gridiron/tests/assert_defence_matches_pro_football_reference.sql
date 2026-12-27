-- an independent check: Pro Football Reference's game totals since 2018 against nflverse's.
-- sacks and interceptions agree on 99.8% of player-games or better, so 0.5% is the limit.
-- tackles are re-scored during the week and the two pick that up at different times: up to 2.9%
-- of a season's player-games differ, nearly all by one tackle. 2019 tackles are skipped: that
-- weekly file is 2% short of Pro Football Reference's own season totals, which match this mart.
-- corrections settle over a season (2023 stood at 5% in its first weeks), so tackles are checked on
-- finished seasons, and sacks and interceptions once there are enough games to tell
with pfr as (

    select p.gsis_id as player_id, d.*
    from {{ ref('stg_pfr_defense') }} d
    join {{ ref('stg_players') }} p on p.pfr_id = d.pfr_id

)

select
    p.season,
    count(*) as player_games,
    avg(iff(coalesce(g.tackles, 0) <> p.pfr_tackles, 1, 0)) as tackles_off,
    avg(iff(coalesce(g.sacks, 0) <> p.pfr_sacks, 1, 0)) as sacks_off,
    avg(iff(coalesce(g.interceptions, 0) <> p.pfr_interceptions, 1, 0)) as interceptions_off
from pfr p
left join {{ ref('fct_defender_game') }} g using (player_id, game_id)
group by 1
having (greatest(sacks_off, interceptions_off) > 0.005 and count(*) >= 2000)
    or (tackles_off > 0.035 and p.season <> 2019
        and p.season in (select season from {{ ref('fct_team_season') }} where is_complete))
