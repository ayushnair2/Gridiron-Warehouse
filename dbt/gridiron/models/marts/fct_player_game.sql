-- two-point conversions are excluded from all three roles: the NFL does not count
-- them toward official passing/rushing/receiving stats, and parity with
-- RAW.PLAYER_STATS only holds once they are filtered out
with passing as (

    select
        passer_player_id as player_id,
        game_id,
        max(passer_player_name) as player_name,
        max(season) as season,
        max(week) as week,
        max(season_type) as season_type,
        max(posteam) as team,
        max(defteam) as opponent,
        sum(pass_attempt) as pass_attempts,
        sum(complete_pass) as completions,
        sum(passing_yards) as passing_yards,
        sum(pass_touchdown) as passing_tds,
        sum(interception) as interceptions,
        sum(sack) as sacks,
        sum(air_yards) as air_yards,
        avg(cpoe) as cpoe,
        sum(epa) as passing_epa,
        avg(epa) as passing_epa_per_play,
        avg(success) as passing_success_rate
    from {{ ref('stg_pbp') }}
    where passer_player_id is not null
      and coalesce(two_point_attempt, 0) = 0
    group by 1, 2

),

-- a lateral on a run credits the yards and touchdown the receiving player gained to
-- that player, as nflverse's player stats do; the attempt and the play's EPA stay with the
-- ball carrier on the snap, and a touchdown goes to whoever scored it (td_player_id)
rush_credits as (

    select
        rusher_player_id as player_id,
        rusher_player_name as player_name,
        game_id, season, week, season_type, posteam, defteam,
        rush_attempt as attempts,
        rushing_yards as yards,
        iff(rush_touchdown = 1 and coalesce(td_player_id, rusher_player_id) = rusher_player_id, 1, 0) as tds,
        epa,
        success
    from {{ ref('stg_pbp') }}
    where rusher_player_id is not null
      and coalesce(two_point_attempt, 0) = 0

    union all

    select
        lateral_rusher_player_id,
        lateral_rusher_player_name,
        game_id, season, week, season_type, posteam, defteam,
        0,
        lateral_rushing_yards,
        -- a player can be their own lateral (an aborted snap picked back up): the touchdown is
        -- already counted above
        iff(rush_touchdown = 1 and td_player_id = lateral_rusher_player_id
            and lateral_rusher_player_id is distinct from rusher_player_id, 1, 0),
        null,
        null
    from {{ ref('stg_pbp') }}
    where lateral_rusher_player_id is not null
      and coalesce(two_point_attempt, 0) = 0

),

rushing as (

    select
        player_id,
        game_id,
        max(player_name) as player_name,
        max(season) as season,
        max(week) as week,
        max(season_type) as season_type,
        max(posteam) as team,
        max(defteam) as opponent,
        sum(attempts) as carries,
        sum(yards) as rushing_yards,
        sum(tds) as rushing_tds,
        -- lateral rows carry null EPA and success, so these stay per carry
        sum(epa) as rushing_epa,
        avg(epa) as rushing_epa_per_play,
        avg(success) as rushing_success_rate
    from rush_credits
    group by 1, 2

),

-- laterals after a catch: same rule as on runs. targets and receptions come only from
-- the targeted receiver's rows, so they don't change
receive_credits as (

    select
        receiver_player_id as player_id,
        receiver_player_name as player_name,
        game_id, season, week, season_type, posteam, defteam,
        1 as is_target,
        complete_pass,
        receiving_yards as yards,
        iff(pass_touchdown = 1 and coalesce(td_player_id, receiver_player_id) = receiver_player_id, 1, 0) as tds,
        air_yards,
        epa,
        success
    from {{ ref('stg_pbp') }}
    where receiver_player_id is not null
      and coalesce(two_point_attempt, 0) = 0

    union all

    select
        lateral_receiver_player_id,
        lateral_receiver_player_name,
        game_id, season, week, season_type, posteam, defteam,
        0,
        0,
        lateral_receiving_yards,
        iff(pass_touchdown = 1 and td_player_id = lateral_receiver_player_id
            and lateral_receiver_player_id is distinct from receiver_player_id, 1, 0),
        null,
        null,
        null
    from {{ ref('stg_pbp') }}
    where lateral_receiver_player_id is not null
      and coalesce(two_point_attempt, 0) = 0

),

receiving as (

    select
        player_id,
        game_id,
        max(player_name) as player_name,
        max(season) as season,
        max(week) as week,
        max(season_type) as season_type,
        max(posteam) as team,
        max(defteam) as opponent,
        sum(is_target) as targets,
        sum(complete_pass) as receptions,
        sum(yards) as receiving_yards,
        sum(tds) as receiving_tds,
        -- null, not zero, before 2006: the source has no air yards for those seasons
        sum(air_yards) as receiving_air_yards,
        sum(epa) as receiving_epa,
        avg(epa) as receiving_epa_per_play,
        avg(success) as receiving_success_rate
    from receive_credits
    group by 1, 2

)

select
    coalesce(passing.player_id, rushing.player_id, receiving.player_id) as player_id,
    coalesce(passing.game_id, rushing.game_id, receiving.game_id) as game_id,
    coalesce(passing.player_name, rushing.player_name, receiving.player_name) as player_name,
    coalesce(passing.season, rushing.season, receiving.season) as season,
    coalesce(passing.week, rushing.week, receiving.week) as week,
    coalesce(passing.season_type, rushing.season_type, receiving.season_type) as season_type,
    coalesce(passing.team, rushing.team, receiving.team) as team,
    coalesce(passing.opponent, rushing.opponent, receiving.opponent) as opponent,

    passing.pass_attempts,
    passing.completions,
    passing.passing_yards,
    passing.passing_tds,
    passing.interceptions,
    passing.sacks,
    passing.air_yards,
    passing.cpoe,
    passing.passing_epa,
    passing.passing_epa_per_play,
    passing.passing_success_rate,

    rushing.carries,
    rushing.rushing_yards,
    rushing.rushing_tds,
    rushing.rushing_epa,
    rushing.rushing_epa_per_play,
    rushing.rushing_success_rate,

    receiving.targets,
    receiving.receptions,
    receiving.receiving_yards,
    receiving.receiving_tds,
    receiving.receiving_air_yards,
    receiving.receiving_epa,
    receiving.receiving_epa_per_play,
    receiving.receiving_success_rate

from passing
full outer join rushing
    on passing.player_id = rushing.player_id
    and passing.game_id = rushing.game_id
full outer join receiving
    on coalesce(passing.player_id, rushing.player_id) = receiving.player_id
    and coalesce(passing.game_id, rushing.game_id) = receiving.game_id
