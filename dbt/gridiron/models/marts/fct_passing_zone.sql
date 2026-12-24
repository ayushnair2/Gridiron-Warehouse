-- throws by depth and direction, per passer and per targeted receiver, regular season.
-- starts in 2006: the source has no air yards or direction before that. sacks and
-- two-point tries are not throws to a zone. a throw with no depth or direction recorded
-- (throwaways, spikes) is kept as zone 'unknown', so attempts add up to the season's
with throws as (

    select
        season,
        passer_player_id,
        receiver_player_id,
        case
            when air_yards is null or pass_location is null then 'unknown'
            when air_yards < 0 then 'behind'
            when air_yards < 10 then 'short'
            when air_yards < 20 then 'medium'
            else 'deep'
        end as depth,
        iff(air_yards is null or pass_location is null, 'unknown', pass_location) as direction,
        complete_pass,
        passing_yards,
        receiving_yards,
        pass_touchdown,
        interception,
        epa,
        air_yards
    from {{ ref('stg_pbp') }}
    where season >= 2006
      and season_type = 'REG'
      and pass_attempt = 1
      and sack = 0
      and coalesce(two_point_attempt, 0) = 0

),

sides as (

    select 'passer' as role, passer_player_id as player_id, passing_yards as yards, throws.* from throws
    where passer_player_id is not null
    union all
    select 'receiver', receiver_player_id, receiving_yards, throws.* from throws
    where receiver_player_id is not null
    union all
    -- the league row a player's map is compared with: every throw that season
    select 'passer', 'LEAGUE', passing_yards, throws.* from throws
    where passer_player_id is not null
    union all
    select 'receiver', 'LEAGUE', receiving_yards, throws.* from throws
    where receiver_player_id is not null

)

select
    role,
    player_id,
    season,
    depth,
    direction,
    count(*) as attempts,
    sum(complete_pass) as completions,
    sum(coalesce(yards, 0)) as yards,
    sum(pass_touchdown) as touchdowns,
    sum(interception) as interceptions,
    sum(epa) as epa,
    sum(air_yards) as air_yards
from sides
group by 1, 2, 3, 4, 5
